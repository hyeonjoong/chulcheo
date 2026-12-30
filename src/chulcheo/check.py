"""Compare every citation of a text with what the session saw."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from html import unescape

from .match import claimed_numbers, closest, denied, find_numbers, find_quote, passage
from .refs import Ref, find, overlap
from .transcript import Seen, Session, Written

FOUND, NOT_THERE, SNIPPET, NEVER, UNKNOWN = "words found", "not there", "snippet only", "never opened", "cannot tell"
VERDICTS = {
    FOUND: "the quotation, or the numbers beside words of the sentence, were in the text the session saw",
    NOT_THERE: "opened, but the quotation or number is not in the text seen",
    SNIPPET: "seen only as a link or a search snippet",
    NEVER: "never opened",
    UNKNOWN: "cannot tell",
}
MARKED = re.compile(
    r"\b(?:not|never|without|could ?n[o']t|cannot|can't|unable to|did ?n[o']t|was ?n[o']t|have ?n[o']t|failed to)[ -]?(?:\w+ ){0,3}(?:open\w*|access\w*|read\b|fetch\w*|verif\w*|view\w*|load\w*|retriev\w*|check\w*|available)"
    r"|\bunverified\b|\bunopened\b|\binaccessible\b|\bunavailable\b|\bdoes not exist\b"
    r"|미확인|확인하지 못|확인 못|열지 못|열어 ?보지 (?:못|않)|읽지 못|접근하지 못|접근할 수 없|열 수 없",
    re.I,
)
QUOTED = re.compile(
    r"\"([^\"\n]{4,600})\"|\u201c([^\u201d\n]{4,600})\u201d|\u300c([^\u300d\n]{4,600})\u300d|\u300e([^\u300f\n]{4,600})\u300f|\u00ab([^\u00bb\n]{4,600})\u00bb"
)
SENTENCE = re.compile(r"(?:[.!?][\"')\]*_\u201d]*(?=\s+[^a-z\s])|(?<=[\uac00-\ud7a3])[.!?](?=\s))")
NUMBERED = re.compile(r"\[(\^?\w{1,20}(?:\s*[,-]\s*\d{1,3})*)\](?!\(|:|\[)")
CITING = r"(?:[(\[][^()\[\]]*|(?:\bsources?|\baccording to|\bsee|\bper|출처)\W{1,4})"  # a file name in brackets or after such a word is a citation
DEFINITION = re.compile(r"^\s*(?:[-*]\s+)?(?:\[(\^?\w{1,20})\]:?|(\d{1,3})[.)])\s+(?=\S)")


@dataclass
class Claim:
    sentence: str
    line: int
    refs: list[Ref] = field(default_factory=list)
    parts: dict[int, str] = field(default_factory=dict)  # which words belong to which reference
    quotes: list[str] = field(default_factory=list)  # quotations with no reference


@dataclass
class Finding:
    source: str
    kind: str
    verdict: str
    access: str  # opened in full, opened in part, link or snippet, given by the user, tried and failed, never seen
    why: str
    sentence: str
    where: str  # document and line
    passage: str = ""
    seen_in: str = ""
    tool: str = ""
    by_model: bool = False
    marked: bool = False
    asked: list[str] = field(default_factory=list)  # quotations and numbers looked for
    online: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def quotes_in(s: str) -> list[str]:
    out = []
    for m in QUOTED.finditer(s):
        q = next(g for g in m.groups() if g).strip()
        long_enough = len(q.split()) >= 3 or len(q) >= 8 and re.search(r"[\uac00-\ud7a3]", q) and " " in q
        if long_enough and not find(q, paths=False):
            out.append(q)
    return out


def _plain(s: str) -> str:
    s = re.sub(r"!?\[([^\[\]]{0,1000})\]\([^()\s]{0,2000}(?:\([^()\s]{0,200}\)[^()\s]{0,200})?(?:\s{1,9}\"[^\"]{0,300}\")?\)", r"\1", s)
    return re.sub(r"[*`]|(?<!\w)_|_(?!\w)", "", s)


def _no_refs(s: str) -> str:
    """The sentence without its references, so that their digits are not taken for claims."""
    for r in reversed(find(s)):
        s = s[: r.start] + " " + s[r.end :]
    s = NUMBERED.sub(" ", s)
    return re.sub(r"\]\([^()]{0,2000}\)|[\[\]]", " ", s)


def _sentences(line: str) -> list[str]:
    out, start = [], 0
    for m in SENTENCE.finditer(line):
        out.append(line[start : m.end()])
        start = m.end()
    return [*out, line[start:]]


def claims_in(text: str) -> list[Claim]:
    """Sentences with references. A reference standing alone belongs to the sentence before it."""
    blank = lambda m: re.sub(r"[^\n]", "", m[0])  # noqa: E731
    text = re.sub(r"^(```|~~~).*?(?:^\1|\Z)", blank, text, flags=re.S | re.M)
    text = re.sub(r"<(script|style)\b.*?(?:</\1>|\Z)", blank, text, flags=re.S | re.I)
    lines = text.split("\n")
    listed: dict[str, list[Ref]] = {}
    used: set[str] = set()
    cited = {name for line in lines for k in NUMBERED.finditer(line) if not (d := DEFINITION.match(line)) or k.start() >= d.end() for name in _expand(k[1])}
    for line in lines:  # an entry of a reference list, but only if its number is cited somewhere
        if (m := DEFINITION.match(line)) and (m[1] or m[2]) in cited and (refs := find(line)):
            listed.setdefault(m[1] or m[2], refs)
    out: list[Claim] = []
    previous: Claim | None = None
    definitions: list[tuple[str, Claim]] = []
    for n, line in enumerate(lines, 1):
        m = DEFINITION.match(line)
        if m and (m[1] or m[2]) in listed and listed[m[1] or m[2]] == find(line):
            c = Claim(line.strip(), n, find(line))
            definitions.append((m[1] or m[2], c))
            previous = None
            continue
        if not line.strip():
            continue
        block = re.match(r"\s*>\s?(.*)", line)
        if not block and re.match(r"\s*(?:[-*+]\s|\d+[.)]\s|#|\|)", line):
            previous = None
        for s in _sentences(line):
            if not s or not s.strip():
                continue
            refs = find(s)
            for k in NUMBERED.finditer(s):
                for name in _expand(k[1]):
                    for r in listed.get(name, []):
                        used.add(name)
                        refs.append(Ref(r.kind, r.shown, r.keys, k.start(), k.end()))
            refs.sort(key=lambda r: r.start)
            words = _no_refs(s)
            if block:
                quote = _plain(words).strip(' >"\u201c\u201d')
                if len(quote.split()) >= 3 and not refs:
                    if previous and previous.quotes and previous.line == n - 1:
                        previous.quotes[-1] += " " + quote
                        previous.sentence += " " + s.strip(" >")
                        previous.line = n
                    else:
                        previous = Claim(s.strip(" >"), n, quotes=[quote])
                        out.append(previous)
                    continue
            alone = refs and not re.search(
                r"[^\W\d_]{3,}",
                re.sub(r"\b(?:sources?|see|via|from|ref|link|doi|pmid|arxiv|and|lines?|pages?|section|table|figure)\b|출처|참고", "", words, flags=re.I),
            )
            if alone and previous:
                same = {k for r in previous.refs for k in r.keys}
                fresh = [r for r in refs if not r.keys & same]
                if not previous.refs:
                    previous.refs = fresh
                    previous.parts = dict.fromkeys(range(len(fresh)), _claim_of(previous))
                    previous.quotes = []
                    previous.sentence += " " + s.strip()
                    if previous not in out:
                        out.append(previous)
                    continue
                refs = fresh
                if not refs:
                    continue
            previous = Claim(s.strip(), n, refs)
            if refs:
                previous.parts = _parts(s, refs)
                out.append(previous)
            else:
                previous.quotes = quotes_in(_plain(s))
                if previous.quotes:
                    out.append(previous)
    out += [c for name, c in definitions if name not in used]
    return sorted(out, key=lambda c: c.line)


def _claim_of(c: Claim) -> str:
    """The words of a claim. A block quotation gets the quotation marks it does without."""
    words = _no_refs(c.sentence)
    return words if quotes_in(_plain(words)) else "\n".join([words, *(f'"{q}"' for q in c.quotes)])


def _expand(names: str) -> list[str]:
    out = []
    for p in re.split(r"\s*,\s*", names):
        if m := re.fullmatch(r"(\d{1,3})\s*-\s*(\d{1,3})", p):
            out += [str(i) for i in range(int(m[1]), min(int(m[2]), int(m[1]) + 50) + 1)]
        else:
            out.append(p)
    return out


def _parts(s: str, refs: list[Ref]) -> dict[int, str]:
    """Words up to a reference belong to it, and what follows the last one belongs to the last one.

    When nothing but its own label comes before the first reference ("According to X, ..."), the words after it are its words.
    """
    out: dict[int, str] = {}
    if len({r.start for r in refs}) == 1:
        return dict.fromkeys(range(len(refs)), _no_refs(s))
    leads = not re.search(r"\d|\"|\u201c", _no_refs(s[: refs[0].start]))
    for i, r in enumerate(refs):
        a = r.start if leads else (refs[i - 1].end if i else 0)
        later = [x.start for x in refs[i + 1 :] if x.start > r.start]
        b = (later[0] if later else len(s)) if leads else (len(s) if not later else r.start)
        piece = s[a:b]
        if not leads and (same := [j for j in range(i) if refs[j].start == r.start]):
            piece = out[same[0]]
        elif not re.search(r"\w{3}", _no_refs(piece)) and i and not leads:
            piece = out[i - 1]  # "claim (a, b)": both carry the claim
        out[i] = _no_refs(piece) if piece not in out.values() else piece
    if leads and not re.search(r"\w{3}", out[0]):  # "a, b: claim"
        return dict.fromkeys(range(len(refs)), _no_refs(s))
    return out


def _sources(session: Session, keys: frozenset[str], at: int) -> list[Seen]:
    names = set(keys)
    grown = True
    while grown:  # a redirect may lead to another redirect
        grown = False
        for a, b in session.aliases:
            if (a & names or b & names) and not (a | b) <= names:
                names |= a | b
                grown = True
    return [x for x in session.seen if x.at <= at and overlap(frozenset(names), x.keys)]


SHARED = "it is in the output of one command that printed several sources, so it may come from another of them"
DENIAL = "it appears only where the fetch tool's answer says that something is not on the page"


@dataclass
class _Look:
    good: bool
    unsure: str = ""
    missing: list[str] = field(default_factory=list)
    passage: str = ""
    rounded: bool = False
    source: Seen | None = None


def _look(claim: str, quotes: list[str], nums: list, texts: list[Seen]) -> _Look:
    """Best result over the texts seen for one source."""
    missing, found, unsure, rounded, best = [], [], "", False, None
    for q in quotes:
        doubtful = None
        for x in texts:
            if span := find_quote(q, x.text):
                doubt = span.doubt or (DENIAL if x.by_model and denied(x.text.raw, *span[:2]) else SHARED if x.shared else "")
                if not doubt:
                    found.append(passage(x.text.raw, *span[:2]))
                    best = best or x
                    break
                doubtful = doubtful or (doubt, x, passage(x.text.raw, *span[:2]))
        else:
            if doubtful:
                unsure, best = doubtful[0], best or doubtful[1]
                found.append(doubtful[2])
            else:
                missing.append(f'"{q}"')
    if nums:
        order = {
            "found": 6,
            "rounded": 5,
            "denied": 4,
            "direction": 4,
            "period": 4,
            "shared": 4,
            "language": 3,
            "other words": 3,
            "apart": 2,
            "other unit": 1,
            "missing": 0,
        }
        results = [(find_numbers(claim, nums, x.text), x) for x in texts]
        for r, x in results:
            if r.span and x.by_model and denied(x.text.raw, *r.span):
                r.state = "denied"
            elif x.shared and r.state in ("found", "rounded"):
                r.state, r.missing = "shared", []
        r, x = max(results, key=lambda p: (order[p[0].state], -len(p[0].missing)))
        if r.state == "missing":
            missing += r.missing
        elif r.state in ("found", "rounded"):
            found.append(passage(x.text.raw, *(r.span or (0, 0))))
            rounded, best = r.state == "rounded", best or x
        else:
            unsure = {
                "apart": "the numbers are in the text, but not near each other",
                "other unit": f"{', '.join(r.missing)} appears only with another unit, or with a percent sign on one side only",
                "other words": "the number is in the text, but the words beside it are not those of this sentence, so it may be about something else",
                "language": "the number is in the text, but in another language, so the words beside it cannot be compared",
                "direction": "the number is in the text, but one side says up and the other says down",
                "period": "the number is in the text, but beside another year or month than in this sentence",
                "denied": DENIAL,
                "shared": SHARED,
            }[r.state]
            if r.span:
                found.append(passage(x.text.raw, *r.span))
            best = best or x
    return _Look(not missing and not unsure, unsure, missing, " | ".join(dict.fromkeys(found)), rounded, best)


def _how(quotes: list[str], nums: list, rounded: bool) -> str:
    out = ["the quotation is in the text"] if quotes else []
    if nums:
        out.append(f"{', '.join(n.shown for n in nums)} found" + (" after rounding" if rounded else ""))
        if not quotes:
            out.append("read the passage to see that it is about the same thing")
    return "; ".join(out)


def judge(session: Session, ref: Ref, claim: str, sentence: str, where: str, at: int, others: Sequence[Ref] = ()) -> Finding:
    claim = _plain(claim)
    quotes = quotes_in(claim)
    bare = QUOTED.sub(" ", claim) if quotes else claim
    nums = claimed_numbers(bare)
    asked = [f'"{q}"' for q in quotes] + [n.shown for n in nums]
    f = Finding(ref.shown, ref.kind, NEVER, "never seen", "", sentence, where, asked=asked, marked=bool(MARKED.search(_no_refs(sentence))))
    known = _sources(session, ref.keys, at)
    opened = [x for x in known if x.level == "opened"]
    if opened:
        texts = [x for x in opened if x.readable]
        whole = any(x.whole for x in opened) or _covered(opened)
        first = next((x for x in opened if x.whole), opened[0])
        f.access = "opened in full" if whole else "opened in part"
        f.seen_in, f.tool, f.by_model = first.where, first.tool, all(x.by_model for x in opened)
        if not texts:
            f.verdict, f.why = UNKNOWN, "it was opened, but no text is in the transcript (an image, or empty output)"
            return f
        if not asked:
            f.verdict, f.why = UNKNOWN, "it was opened, but the sentence has no quotation or number to look for"
            f.passage = max((closest(claim, x.text) for x in texts), key=len)
            return f
        look = _look(bare, quotes, nums, texts)
        f.passage = look.passage
        if look.source:
            f.seen_in, f.tool, f.by_model = look.source.where, look.source.tool, look.source.by_model
        if look.good:
            f.verdict = FOUND
            f.why = _how(quotes, nums, look.rounded)
        elif look.missing:
            f.verdict, f.why = NOT_THERE, f"not found: {', '.join(look.missing)}"
            f.passage = f.passage or max((closest(claim, x.text) for x in texts), key=len)
            for o in others:
                if not o.keys & ref.keys:
                    t = [x for x in _sources(session, o.keys, at) if x.level == "opened" and x.readable]
                    if t and _look(bare, quotes, nums, t).good:
                        f.verdict, f.why = UNKNOWN, f"{', '.join(look.missing)} is not in this source, but it is in {o.shown}, cited in the same sentence"
                        break
        else:
            f.verdict, f.why = UNKNOWN, look.unsure
        return f
    tried = next((x for x in known if x.level == "failed"), None)
    linked = [x for x in known if x.level == "mentioned"]
    if linked:
        f.verdict, f.access, f.seen_in = SNIPPET, "link or snippet", linked[0].where
        f.why = f"it appears in {linked[0].tool}, but was not opened"
        if asked:
            look = _look(bare, quotes, nums, linked)
            f.passage = look.passage if look.good else ""
            f.why += "; the quotation or number is in that text" if look.good else "; the quotation or number is not in that text either"
    if tried:
        f.why = f"opening it failed: {tried.note or 'no text came back'}" + (f"; {f.why}" if f.why else "")
        f.seen_in, f.tool = tried.where, tried.tool
        f.access = f.access if linked else "tried and failed"
    elif not linked and (user := next((x for x in known if x.level == "user"), None)):
        f.access, f.why, f.seen_in = "given by the user", "the user named it, and the session did not open it", user.where
    elif not linked:
        f.why = "the session never saw this source"
        if ref.kind == "url" and (site := _same_site(session, ref, at)):
            f.why += f", though it opened {site} on the same site"
    return f


def _covered(opened: list[Seen]) -> bool:
    """Several partial reads of one file may add up to all of it."""
    ranges = sorted(x.lines for x in opened if x.lines)
    if not ranges:
        return False
    end = 0
    for a, b, _ in ranges:
        if a > end + 1:
            return False
        end = max(end, b)
    return end >= max(r[2] for r in ranges)


def _same_site(session: Session, ref: Ref, at: int) -> str:
    host = next((k.split("/")[0] for k in ref.keys if k.startswith("url:")), "")
    for x in session.seen:
        if host and x.level == "opened" and x.at <= at:
            for k in sorted(x.keys):
                if k.split("/")[0] == host:
                    return k.removeprefix("url:")
    return ""


def loose_quote(session: Session, quote: str, sentence: str, where: str, at: int) -> Finding | None:
    """A quotation with no reference: is it anywhere in what the session read, or what the user wrote?"""
    f = Finding(
        "no source named",
        "quotation",
        UNKNOWN,
        "",
        "this quotation is in no text the session read; it names no source, so it may be a phrase of the agent's own",
        sentence,
        where,
        asked=[f'"{quote}"'],
    )
    for x in session.seen:
        if x.level != "failed" and x.at <= at and (span := find_quote(quote, x.text)):
            f.passage, f.seen_in, f.tool, f.by_model = passage(x.text.raw, *span[:2]), x.where, x.tool, x.by_model
            if doubt := span.doubt or (DENIAL if x.by_model and denied(x.text.raw, *span[:2]) else ""):
                f.why = doubt
            elif x.level == "opened":
                f.verdict, f.access, f.why = FOUND, "opened in full" if x.whole else "opened in part", "found by its words"
                f.source = next(iter(sorted(x.keys)), "").partition(":")[2]
            elif x.level == "user":
                f.verdict, f.access, f.why, f.source = FOUND, "given by the user", "the user wrote this", "user message"
            else:
                f.verdict, f.access, f.why = SNIPPET, "link or snippet", f"found in {x.tool}"
            return f
    return f


def _from_html(text: str) -> str:
    """Visible text of a page, line numbers kept, with each link address after its words."""
    text = re.sub(r"<(script|style)\b.*?(?:</\1>|\Z)|<!--.*?(?:-->|\Z)", lambda m: "\n" * m[0].count("\n"), text, flags=re.S | re.I)
    text = re.sub(r"<a\b[^<>]{0,300}?href=[\"'](https?://[^\"'<>]{1,2000})[\"'][^<>]{0,300}>(.{0,500}?)</a>", r"\2 (\1)", text, flags=re.S | re.I)
    return unescape(re.sub(r"<[^<>]*>", lambda m: "\n" * m[0].count("\n"), text))


def check(session: Session, doc: Written) -> list[Finding]:
    out: list[Finding] = []
    text = unicodedata.normalize("NFC", doc.text)  # as the sources are; macOS can write Korean in parts
    for c in claims_in(_from_html(text) if doc.name.lower().endswith((".html", ".htm")) else text):
        where = f"{doc.name}:{c.line}"
        for q in c.quotes:
            if f := loose_quote(session, q, _plain(c.sentence), where, doc.at):
                out.append(f)
        done: set[tuple[frozenset[str], str]] = set()
        for i, r in enumerate(c.refs):
            part = c.parts.get(i, "")
            if (r.keys, part) in done:
                continue
            done.add((r.keys, part))
            if r.kind == "path" and skip_path(session, r, part, c.sentence, doc):
                continue
            out.append(judge(session, r, part, c.sentence, where, doc.at, c.refs))
    return out


def skip_path(session: Session, r: Ref, claim: str, sentence: str, doc: Written) -> bool:
    """File names are everywhere in an agent's messages. Leave out files it wrote itself, and unopened ones that are not cited for a quotation or number."""
    if any(overlap(r.keys, frozenset({k})) for k in session.wrote):
        return True
    if any(x.level != "user" for x in _sources(session, r.keys, doc.at)):
        return False
    claim = _plain(claim)
    if quotes_in(claim):
        return False
    return not (claimed_numbers(claim) and re.search(CITING + re.escape(r.shown), sentence, re.I))


def documents(session: Session, last_only: bool = False) -> list[Written]:
    turn = session.turns
    docs = [m for m in session.messages if not last_only or m.turn == turn]
    return docs + [f for f in session.files.values() if not last_only or f.turn == turn]
