"""Look for quotations and numbers in the text a session received."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

NEAR = 400  # characters within which all numbers of one sentence have to appear
GAP = 1500  # characters that an ellipsis in a quotation may skip


def squash(text: str) -> tuple[str, list[int]]:
    """Letters and digits only, lower case, with the position of each in the original.

    Spaces, quotation marks, hyphens and line breaks go. A point between digits stays, so 3.5 is not 35.
    """
    out: list[str] = []
    pos: list[int] = []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch).lower():
            if c.isalnum() or c == "%" or (c == "." and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit()):
                out.append(c)
                pos.append(i)
    return "".join(out), pos


class Text:
    """A source text with its squashed form and numbers, computed once."""

    def __init__(self, raw: str):
        self.raw = unicodedata.normalize("NFC", raw)
        self._squash: tuple[str, list[int]] | None = None
        self._numbers: list[Number] | None = None
        self._periods: list[Period] | None = None

    @property
    def flat(self) -> tuple[str, list[int]]:
        if self._squash is None:
            self._squash = squash(self.raw)
        return self._squash

    @property
    def numbers(self) -> list[Number]:
        if self._numbers is None:
            self._numbers = numbers(self.raw, words=True)
        return self._numbers

    @property
    def periods(self) -> list[Period]:
        if self._periods is None:
            self._periods = periods(self.raw)
        return self._periods


def passage(text: str, a: int, b: int, around: int = 60) -> str:
    """The stretch a..b with a little context, on one line, cut at word limits."""
    lo, hi = max(0, a - around), min(len(text), b + around)
    while lo > 0 and lo < a and not text[lo - 1].isspace():
        lo += 1
    while hi < len(text) and hi > b and not text[hi].isspace():
        hi -= 1
    s = " ".join(text[lo:hi].split())
    return ("... " if lo else "") + s + (" ..." if hi < len(text) else "")


def _whole(raw: str, a: int, b: int) -> bool:
    """The match must not start or end inside a word: "able" is not a quotation of "unable"."""
    if a > 0 and raw[a - 1].isalnum() and raw[a].isalnum():
        return False
    if b < len(raw) and raw[b].isalnum() and raw[b - 1].isalnum():
        return "\uac00" <= raw[b] <= "\ud7a3"  # Korean particles attach to the word before them
    return True


class Quote(NamedTuple):
    start: int
    end: int
    doubt: str = ""  # the words are there, but what was left out may change what they say


NEGATION = r"\b(?:not|never|no|nor|neither|unable|without|cannot)\b|n['\u2019]t\b"
SKIPPED = re.compile(rf"{NEGATION}|\uc54a|\ubabb|\uc5c6|\uc544\ub2c8", re.I)
TURNED = re.compile(r"(?:\b(?:not|never|no|cannot)|n['\u2019]t)\s+\Z", re.I)


def _doubt(raw: str, spans: list[tuple[int, int]]) -> str:
    if TURNED.search(raw[max(0, spans[0][0] - 12) : spans[0][0]]):
        return "the words are there, but right after a negation that the quotation leaves out"
    for (_, a), (b, _) in zip(spans, spans[1:], strict=False):
        if SKIPPED.search(raw[a:b]):
            return "the parts are there, but the words left out between them contain a negation"
        if re.search(r"[.!?]\s", raw[a:b]):
            return "the parts are there, but in different sentences"
    return ""


def find_quote(quote: str, text: Text) -> Quote | None:
    """The first clean match, or else the first doubtful one."""
    parts = [p for p in (squash(unicodedata.normalize("NFC", p))[0] for p in re.split(r"\.\.\.+|\u2026|\[[^\]]*\]", quote)) if p]
    if not parts:
        return None
    flat, pos = text.flat
    start = 0
    doubtful: Quote | None = None
    while (hit := flat.find(parts[0], start)) >= 0:
        start = hit + 1
        spans = [(pos[hit], pos[hit + len(parts[0]) - 1] + 1)]
        at = hit + len(parts[0])
        ok = _whole(text.raw, *spans[0])
        for p in parts[1:]:
            nxt = flat.find(p, at, at + GAP + len(p)) if ok else -1
            while nxt >= 0 and not _whole(text.raw, pos[nxt], pos[nxt + len(p) - 1] + 1):
                nxt = flat.find(p, nxt + 1, at + GAP + len(p))
            if nxt < 0:
                ok = False
                break
            spans.append((pos[nxt], pos[nxt + len(p) - 1] + 1))
            at = nxt + len(p)
        if ok:
            q = Quote(spans[0][0], spans[-1][1], _doubt(text.raw, spans))
            if not q.doubt:
                return q
            doubtful = doubtful or q
    return doubtful


@dataclass(frozen=True)
class Number:
    shown: str
    value: Decimal
    percent: bool
    start: int
    end: int
    step: Decimal  # size of the last digit given, for rounding
    unit: str = ""


UNIT = re.compile(
    r"[\s-]?(mg|mcg|ug|g|kg|ml|mm|cm|km|m|met(?:er|re)s?|ms|s|sec(?:ond)?s?|min(?:ute)?s?|h|hours?|days?|weeks?|months?|years?|k?hz|db|[kmgt]b)\b"
    r"|\s?(\ucd08|\uc2dc\uac04|\uac1c\uc6d4|\ub144)",
    re.I,
)
UNITS = {"sec": "s", "second": "s", "min": "minute", "h": "hour", "meter": "m", "metre": "m", "mcg": "ug", "\ucd08": "s", "\uc2dc\uac04": "hour", "\uac1c\uc6d4": "month", "\ub144": "year"}  # fmt: skip


def _unit(text: str, end: int) -> str:
    if not (m := UNIT.match(text, end)):
        return ""
    u = (m[1] or m[2]).lower()
    u = u.rstrip("s") if len(u) > 2 else u
    return UNITS.get(u, u)


SCALE = {
    "thousand": 10**3, "k": 10**3, "million": 10**6, "mn": 10**6, "m": 10**6, "billion": 10**9, "bn": 10**9, "b": 10**9, "trillion": 10**12,
    "\ucc9c": 10**3, "\ub9cc": 10**4, "\ubc31\ub9cc": 10**6, "\ucc9c\ub9cc": 10**7, "\uc5b5": 10**8, "\uc870": 10**12,
}  # fmt: skip
NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.,])(?:[$\u20ac\u00a3\u20a9]\s?)?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d|[.,]\d)"
    r"(?:\s?(\ubc31\ub9cc|\ucc9c\ub9cc|\ucc9c|\ub9cc|\uc5b5|\uc870)|\s?(thousand|million|billion|trillion|mn|bn)\b|((?-i:[kKMB]))\b)?"
    r"(?:[\s-]?(\\?%|\uff05|percent(?:age points?)?\b|per cent\b|\ud37c\uc13c\ud2b8|\ud504\ub85c(?![\uac00-\ud7a3])))?",
    re.I,
)
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
}
WORD = re.compile(r"\b(" + "|".join(WORDS) + r")\b(?![-\s](?:one|two|three|four|five|six|seven|eight|nine)\b)(\s(?:percent|per cent)\b)?", re.I)


def _korean_pair(text: str, a: Number, b: Number) -> bool:
    unit = SCALE.get(a.shown[-1], 0) if a.shown[-1] in "\ucc9c\ub9cc\uc5b5\uc870" else 0
    return 0 < b.value < unit and re.fullmatch(r"\s?", text[a.end : b.start]) is not None and not b.percent


def numbers(text: str, words: bool = False) -> list[Number]:
    out = []
    for m in NUMBER.finditer(text):
        after = text[m.end() : m.end() + 1]
        if (
            after
            and re.match(r"[A-Za-z_]", after)
            and not (m[2] or m[3] or m[4] or m[5])
            and not re.match(r"(?:ms|s|h|g|kg|mg|cm|mm|km|m|Hz|GB|MB|KB|x|px|C|F|th|st|nd|rd)\b", text[m.end() :])
        ):
            continue  # part of a name such as 3D or 7zip
        digits = m[1].replace(",", "")
        try:
            v = Decimal(digits)
        except InvalidOperation:
            continue
        scale = SCALE[(m[2] or m[3] or m[4] or "").lower()] if (m[2] or m[3] or m[4]) else 1
        step = Decimal(1).scaleb(-len(digits.partition(".")[2])) * scale
        new = Number(" ".join(m[0].split()), v * scale, bool(m[5]), m.start(), m.end(), step, _unit(text, m.end()))
        if out and _korean_pair(text, out[-1], new):
            old = out.pop()  # 3만 5천 is one number
            new = Number(" ".join(text[old.start : new.end].split()), old.value + new.value, new.percent, old.start, new.end, new.step, new.unit)
        elif out and new.percent and not out[-1].percent and re.fullmatch(r"\s?(?:-|~|\u2013|to)\s?", text[out[-1].end : new.start]):
            out[-1] = replace(out[-1], percent=True)  # 3-5%
        out.append(new)
    if words:
        for m in WORD.finditer(text):
            out.append(Number(m[0], Decimal(WORDS[m[1].lower()]), bool(m[2]), m.start(), m.end(), Decimal(1)))
        out.sort(key=lambda n: n.start)
    return out


LABEL = re.compile(
    r"(?:\b(?:figure|fig\.?|table|section|sec\.?|chapter|page|pages|pp?\.|line|lines|step|item|version|v|rfc|iso|no\.|appendix|note|source|ref(?:erence)?)|\ud45c|\uadf8\ub9bc)\s*#?(?:\d+\s*(?:-|,|and|to)\s*)?$",
    re.I,
)


def claimed_numbers(claim: str) -> list[Number]:
    """Numbers of a sentence worth looking for. Labels (Table 2), list markers and publication years are left out."""
    out = []
    for n in numbers(claim, words=True):
        if n.shown[0].isalpha() and not n.percent:
            continue  # "one" and "three" are too common to look for
        before, after = claim[: n.start], claim[n.end :]
        year = re.fullmatch(r"(?:1[89]|20)\d\d", n.shown)
        if re.search(r"[A-Za-z]-$", before):
            continue  # a name such as Covid-19
        if LABEL.search(before[-30:]) or not before.strip(" -*#\t") and re.match(r"[.)]\s", after):
            continue
        if year and (re.search(r"[(,]\s*$", before) and re.match(r"[a-z]?\s*[),;]", after) or re.search(r"et al\.?,?\s*\(?$", before)):
            continue
        if (
            re.search(r"\d[-/.]$", before)
            and re.match(r"[-/.]\d", after)
            or re.match(r"[-/]\d{1,2}[-/]\d", after)
            or re.search(r"\d{4}[-/]\d{1,2}[-/]$", before)
        ):
            continue  # dates such as 2026-05-01
        out.append(n)
    return out


def _same(want: Number, have: Number) -> int:
    """0 no, 1 only with another unit or percent sign, 2 yes after rounding, 3 yes."""
    if want.value == have.value:
        return 1 if want.percent != have.percent or want.unit and have.unit and want.unit != have.unit else 3
    if have.step < want.step and abs(want.value - have.value) * 2 <= want.step and (want.percent == have.percent) and (not want.unit or not have.unit or want.unit == have.unit):
        return 2
    return 0


@dataclass
class NumberResult:
    state: str  # found, rounded, direction, period, language, apart, other words, other unit, missing
    missing: list[str]
    span: tuple[int, int] | None = None


STOP = set(
    "that this with from have been were which their about than into over also more most some only when while where after before between according says said report reported source found the and for was are has had not but its all can may who how our out per they them there these those".split()
)


COUNTER = re.compile(r"\d%?\s?(?:[\ubc31\ucc9c\ub9cc\uc5b5\uc870]{1,3}\s?)?[\uac00-\ud7a3]+")  # the word that counts, as in 120 people
UP = re.compile(r"\b(?:rose|ris(?:e|en|es|ing)|increas\w*|grew|grow\w*|gain\w*|climb\w*|higher|more)\b|\uc99d\uac00|\ub298\uc5c8|\ub298\uc5b4|\uc0c1\uc2b9|\uc62c\ub790", re.I)
DOWN = re.compile(r"\b(?:fell|fall(?:s|en|ing)?|decreas\w*|drop\w*|declin\w*|reduc\w*|shrank|lower|fewer|less)\b|\uac10\uc18c|\uc904\uc5c8|\uc904\uc5b4|\ud558\ub77d|\ub5a8\uc5b4\uc84c|\ub0b4\ub838", re.I)


def content_words(s: str) -> set[str]:
    s = COUNTER.sub(" ", s)
    en = {w[:5] for w in re.findall(r"[a-z]{3,}", s.lower()) if w not in STOP and w not in WORDS}
    return en | {w[:2] for w in re.findall(r"[\uac00-\ud7a3]{2,}", s)}


def _hangul(words: set[str]) -> bool:
    return any("\uac00" <= w[0] <= "\ud7a3" for w in words)


END = re.compile(r"[.!?][\"')\]]{0,3}\s|\u3002|\n")


def _wrapped(raw: str, m: re.Match) -> bool:
    """A line break inside running text: the line before it is long, and text follows."""
    return m[0] == "\n" and m.start() - (raw.rfind("\n", 0, m.start()) + 1) >= 50 and raw[m.end() : m.end() + 1].isalnum()


def sentence(raw: str, a: int, b: int) -> tuple[int, int]:
    """Where the sentences or lines that hold a..b begin and end, at most 300 characters away."""
    lo, hi = max(0, a - 300), min(len(raw), b + 300)
    start = max((m.end() for m in END.finditer(raw, lo, a) if not _wrapped(raw, m)), default=lo)
    stop = next((m.end() for m in END.finditer(raw, b, hi) if not _wrapped(raw, m)), hi)
    return start, stop


DENIED = re.compile(
    r"\b(?:page|article|document|text|content|source|site|website|report|paper|excerpt|abstract)\b[^.]{0,60}?(?:\b(?:not|never|no|nothing|without)\b|n['\u2019]t\b)"
    r"|\b(?:no|not|n't)\b[^.]{0,30}\b(?:mention|appear|contain|present|includ|stated|found (?:in|on))"
    r"|(?:\ub0b4\uc6a9|\uc5b8\uae09|\uc815\ubcf4|\ud398\uc774\uc9c0|\ubb38\uc11c|\ub098\uc624|\ud3ec\ud568|\uae30\uc7ac)[^.]{0,20}(?:\uc5c6|\uc54a|\ubabb)",
    re.I,
)


def denied(raw: str, a: int, b: int) -> bool:
    """A fetch tool's model answers "the page does not mention 40": the 40 comes from the question."""
    start, stop = sentence(raw, a, b)
    return bool(DENIED.search(raw[start:a] + " ~ " + raw[b:stop]))


def _counted(text: str, end: int) -> str:
    """The word right after a number, as in "17 employees"."""
    m = re.match(r"\s([A-Za-z]{3,})", text[end : end + 40])
    if m:
        return m[1].lower()[:5] if m[1].lower() not in STOP else ""
    return m[1] if (m := re.match(r"\s?([\uac00-\ud7a3])", text[end : end + 2])) else ""


CLAUSE = re.compile(r"[,;]\s|\b(?:and|but|while|whereas)\b")


def _belongs_to_other(words: set[str], h: Number, text: Text, start: int, stop: int) -> bool:
    """In "the north has 210 pupils and the south has 340 pupils", north belongs to 210 and not to 340."""
    noun = _counted(text.raw, h.end)
    cuts = [start, *(m.start() for m in CLAUSE.finditer(text.raw, start, stop)), stop]
    clauses = [(a, b) for a, b in zip(cuts, cuts[1:], strict=False)]
    own = next((content_words(text.raw[a:b]) for a, b in clauses if a <= h.start < b), set())
    first = bisect_left(text.numbers, start, key=lambda n: n.start)
    for n in text.numbers[first : first + 40]:
        if n.start >= stop:
            break
        if noun and n.value != h.value and _counted(text.raw, n.end) == noun:
            other = next((content_words(text.raw[a:b]) for a, b in clauses if a <= n.start < b), set())
            if words & (other - own):
                return True
    return False


class Period(NamedTuple):
    start: int
    end: int
    kind: str  # year, month
    names: frozenset[str]


_Y = r"(?:1[89]|20)\d\d"
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_IN = r"(?<!than )\b(?i:in|during|until|for|by|of|on)\s(?i:early |late |mid-|the year |fiscal )?"
YEAR = re.compile(
    # "in 2000 boats" is a count; "in 2031 was" is a year
    rf"(?:{_IN}|\b(?:{_MONTHS})\s)({_Y}(?:\s?(?:[-\u2013]|to|and|or)\s?{_Y})*)(?![\d%]|[.,/-]\d|\s(?!was|has|is|does)[a-z]+s\b|\s(?:people|men|women|children)\b)"
    rf"|^\|?[ \t]*({_Y})[ \t]*[|\t:]|(?<!\d)({_Y})\ub144",
    re.M,
)
MONTH = re.compile(rf"{_IN}(?:\d{{1,2}}\s)?({_MONTHS})\b|^\|?[ \t]*({_MONTHS})[ \t]*[|\t:]|(?<!\d)(\d{{1,2}})\uc6d4", re.M)


def periods(text: str) -> list[Period]:
    """Years and months that say when: "in 2031", "2031 |" at the start of a table row, and the Korean forms."""
    out = [Period(m.start(), m.end(), "year", frozenset(re.findall(_Y, m[0]))) for m in YEAR.finditer(text)]
    out += [Period(m.start(), m.end(), "month", frozenset({m[1] or m[2] or str(int(m[3]))})) for m in MONTH.finditer(text)]
    return sorted(out)


def _when(n: Number, text: Text, kind: str) -> frozenset[str]:
    """The year or month a number belongs to, or nothing if that is not clear."""
    start, stop = sentence(text.raw, n.start, n.end)
    first = bisect_left(text.periods, start, key=lambda p: p.start)
    near = [p for p in text.periods[first : first + 40] if p.start < stop]
    inside = [p for p in near if p.kind == kind]
    if len({p.names for p in inside}) > 1:
        lo, hi = start, stop
        for m in CLAUSE.finditer(text.raw, start, stop):
            if any(p.end == m.start() and p.start - lo <= 5 for p in near):
                continue  # "In 2031, 48,200 came": the comma does not part the two
            if m.start() < n.start:
                lo = m.start()
            else:
                hi = m.start()
                break
        inside = [p for p in inside if lo <= p.start < hi]
    if len({p.names for p in inside}) > 1:  # "from 39,750 in 2030 to 48,200 in 2031"; in Korean the year comes first
        korean = any(text.raw[p.end - 1] in "\ub144\uc6d4" for p in inside)
        p = next((p for p in reversed(inside) if p.end <= n.start), None) if korean else next((p for p in inside if p.start >= n.end), None)
        if p is None:
            return frozenset()
        a, b = (p.end, n.start) if korean else (n.end, p.start)
        i = bisect_left(text.numbers, a, key=lambda x: x.start)
        between = [x for x in text.numbers[i : i + 40] if x.start < b and not x.shown.isalpha() and not any(q.start <= x.start < q.end for q in near)]
        inside = [] if between else [p]
    return inside[0].names if inside else frozenset()


def _another_time(claim: Text, want: list[Number], text: Text, have: list[Number]) -> bool:
    """39,750 in 2031 is not 39,750 in 2030. Only when both sides say clearly when."""
    for w, h in zip(want, have, strict=True):
        if any(p.start <= w.start < p.end for p in claim.periods):
            continue
        for kind in ("year", "month"):
            a = _when(w, claim, kind)
            if a and (b := _when(h, text, kind)) and not a & b:
                return True
    return False


def find_numbers(claim: str, want: list[Number], text: Text) -> NumberResult:
    """All numbers of a claim within NEAR characters of each other, in sentences that share half of its words.

    A single number is also accepted when the same English word follows it on both sides.
    """
    hits: list[tuple[int, int, int, int]] = []  # start, end, which wanted number, quality
    at: dict[int, Number] = {}
    best = [0] * len(want)
    for h in text.numbers:
        for i, w in enumerate(want):
            if q := _same(w, h):
                best[i] = max(best[i], q)
                hits.append((h.start, h.end, i, q))
                at[h.start] = h
    if gone := [w.shown for w, b in zip(want, best, strict=True) if b == 0]:
        return NumberResult("missing", gone)
    if weak := [w.shown for w, b in zip(want, best, strict=True) if b == 1]:
        return NumberResult("other unit", weak)
    hits = [h for h in hits if h[3] > 1]
    words = content_words(claim)
    up, down = bool(UP.search(claim)), bool(DOWN.search(claim))
    doubt: NumberResult | None = None
    lo = 0
    count = [0] * len(want)
    said = Text(claim)
    last = [0] * len(want)
    for a, b, i, _ in hits:
        count[i] += 1
        last[i] = a
        while hits[lo][0] < b - NEAR or count[hits[lo][2]] > 1:
            count[hits[lo][2]] -= 1
            lo += 1
        if not all(count):
            continue
        span = (hits[lo][0], b)
        start, stop = sentence(text.raw, *span)
        near = text.raw[start:stop]
        beside = content_words(near)
        if not beside:  # a row of bare numbers: look at the lines around it, such as a table head
            near = text.raw[max(0, span[0] - 200) : span[1] + 200]
            beside = content_words(near)
        same_noun = len(want) == 1 and (noun := _counted(claim, want[0].end)).isascii() and noun and noun == _counted(text.raw, b)
        if words and (same_noun or 2 * len(words & beside) >= len(words)):
            if up != down and (UP if down else DOWN).search(near) and not (UP if up else DOWN).search(near):
                state = "direction"
            elif len(want) == 1 and _belongs_to_other(words, at[span[0]], text, start, stop):
                state = "other words"
            elif said.periods and _another_time(said, want, text, [at[a] for a in last]):
                state = "period"
            else:
                return NumberResult("rounded" if 2 in best else "found", [], span)
        else:
            state = "language" if words and beside and _hangul(words) != _hangul(beside) else "other words"
        doubt = doubt or NumberResult(state, [w.shown for w in want], span)
    return doubt or NumberResult("apart", [w.shown for w in want])


def closest(claim: str, text: Text) -> str:
    """The sentence of the source that shares most words with the claim, or nothing if few are shared."""
    want = content_words(claim)
    if not want:
        return ""
    best, where = 0.0, ""
    for m in re.finditer(r"[^\n.!?]+(?:[.!?](?=\S)[^\n.!?]*)*[.!?]?", text.raw):
        if len(m[0]) > 15 and (score := len(want & content_words(m[0])) / len(want)) > best:
            best, where = score, m[0]
    where = " ".join(where.split())
    return (where[:240] + (" ..." if len(where) > 240 else "")) if best >= 0.4 else ""
