"""Find references in text and give each one keys, so that two spellings of the same source match."""

from __future__ import annotations

import re
from bisect import bisect_left, insort
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

URL = re.compile(r"https?://[^\s<>\"'`|\\^{}\u3000-\u303f\uac00-\ud7a3\u201c\u201d\u2018\u2019]+", re.I)
DOI = re.compile(r"(?:\bdoi:\s*)?\b(10\.\d{4,9}/[^\s<>\"'`|,;\]}\uac00-\ud7a3]+)", re.I)
ARXIV = re.compile(r"\barxiv(?:\.org)?[:\s]\s*(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
PMID = re.compile(r"\bPMID:?\s*(\d{4,9})\b", re.I)
EXT = "md|markdown|txt|rst|pdf|csv|tsv|json|jsonl|html?|xml|ya?ml|toml|docx|xlsx|pptx|tex|bib|log|ipynb|py|js|jsx|ts|tsx|go|rs|java|kt|swift|c|h|cc|cpp|hpp|cs|rb|php|sh|sql|r|ini|cfg|conf|png|jpe?g|gif|svg|webp"
PATH = re.compile(
    rf"(?<![\w/.:@~+-])((?:~|\.{{1,2}}|[A-Za-z]:)?[\\/]?(?:[\w.\-+@]{{1,100}}[\\/]){{0,30}}[\w.\-+@]{{0,100}}\w\.(?:{EXT}))(?![\w/\\])(?!\.\w)(?::(\d+)(?:-\d+)?)?",
    re.I,
)
TRACKING = re.compile(r"^(?:utm_\w+|fbclid|gclid|ref|source|via)$", re.I)
LOCAL = re.compile(r"^(?:localhost|127\.|0\.0\.0\.0|\[::1\]|10\.|192\.168\.)|\.(?:local|localhost)$", re.I)


@dataclass(frozen=True)
class Ref:
    kind: str  # url, doi, arxiv, pmid, path
    shown: str
    keys: frozenset[str]
    start: int
    end: int


def _trim(s: str) -> str:
    """Drop punctuation that belongs to the sentence, keep balanced brackets such as /Tea_(drink)."""
    while s:
        if s[-1] in ".,;:!?*_":
            s = s[:-1]
        elif s[-1] in ")]" and s.count(s[-1]) > s.count("(["[")]".index(s[-1])]):
            s = s[:-1]
        else:
            break
    return s


def url_keys(url: str) -> frozenset[str]:
    """Keys of a web address. A DOI, arXiv id or PMID inside the address counts as a key too."""
    try:
        p = urlsplit(url.strip())
        host = (p.hostname or "").lower().removeprefix("www.")
        port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    except ValueError:
        return frozenset({f"url:{url.strip()}"})
    path = unquote(p.path).rstrip("/")
    keys = set()
    if host in ("arxiv.org", "export.arxiv.org") and (m := re.match(r"/(?:abs|pdf|html)/(\d{4}\.\d{4,5})", path)):
        return frozenset({f"arxiv:{m[1]}"})
    if host == "export.arxiv.org" and path == "/api/query" and (ids := re.findall(r"\d{4}\.\d{4,5}", dict(parse_qsl(p.query)).get("id_list", ""))):
        return frozenset(f"arxiv:{i}" for i in ids)
    if host == "pubmed.ncbi.nlm.nih.gov" and (m := re.match(r"/(\d+)$", path)):
        return frozenset({f"pmid:{m[1]}"})
    if m := re.search(r"/(10\.\d{4,9}/.+)$", path):
        doi = re.sub(r"(?:/(?:full|pdf|abstract|epdf|html)|\.pdf)$", "", m[1].lower())
        keys |= doi_keys(doi)
        if host in ("doi.org", "dx.doi.org"):
            return frozenset(keys)
    if host == "raw.githubusercontent.com" and (m := re.match(r"/([^/]+/[^/]+)/(?:refs/heads/)?(.+)$", path)):
        host, path = "github.com", f"/{m[1]}/blob/{m[2]}"
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)))
    keys.add(f"url:{host}{port}{path}" + (f"?{query}" if query else ""))
    return frozenset(keys)


def doi_keys(doi: str) -> frozenset[str]:
    doi = doi.lower()
    if m := re.match(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", doi):
        return frozenset({f"arxiv:{m[1]}"})
    return frozenset({f"doi:{doi}"})


def path_key(path: str) -> str:
    p = re.sub(r"/+", "/", path.replace("\\", "/"))
    parts: list[str] = []
    for part in p.split("/"):
        if part == ".." and parts and parts[-1] not in ("", ".."):
            parts.pop()
        elif part not in (".", "~", ".."):
            parts.append(part)
    return "path:" + "/".join(parts)


def _name(key: str) -> str:
    return key.rstrip("/").rpartition("/")[2].removeprefix("path:")


def same_path(cited: str, seen: str) -> bool:
    """A cited path may be shorter than the opened one: notes/a.md matches /work/notes/a.md."""
    if _name(cited) != _name(seen):  # quick, since a long session compares many thousands
        return False
    a, b = (k.removeprefix("path:").strip("/").split("/") for k in (cited, seen))
    if len(b) <= len(a) and not re.match(r"path:(?:/|[A-Za-z]:/)", seen):
        return a[-len(b) :] == b  # opened by a relative path, cited by a longer one
    if cited.startswith("path:/") or re.match(r"path:[A-Za-z]:/", cited):
        return a == b
    return len(a) <= len(b) and b[-len(a) :] == a


def overlap(cited: frozenset[str], seen: frozenset[str]) -> bool:
    if cited & seen:
        return True
    return any(same_path(c, s) for c in cited if c.startswith("path:") for s in seen if s.startswith("path:"))


def find(text: str, paths: bool = True) -> list[Ref]:
    out: list[Ref] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        i = bisect_left(taken, (b, 0))  # the last one that starts before b
        return i == 0 or taken[i - 1][1] <= a

    for m in URL.finditer(text):
        u = _trim(m[0])
        try:
            host = urlsplit(u).hostname or ""
        except ValueError:
            continue
        if host and not LOCAL.search(host):
            out.append(Ref("url", u, url_keys(u), m.start(), m.start() + len(u)))
        elif host:  # a local address is not a source, but must not be read as a path either
            out.append(Ref("local", u, frozenset(), m.start(), m.start() + len(u)))
    taken = [(r.start, r.end) for r in out]
    for rx, kind in ((DOI, "doi"), (ARXIV, "arxiv"), (PMID, "pmid")):
        for m in rx.finditer(text):
            v = _trim(m[1])
            end = m.start(1) + len(v)
            if free(m.start(), end):
                keys = doi_keys(v) if kind == "doi" else frozenset({f"{kind}:{v}"})
                end = m.end() if kind == "arxiv" else end  # with its version
                out.append(Ref(kind, text[m.start() : end], keys, m.start(), end))
                insort(taken, (m.start(), end))
    if paths:
        for m in PATH.finditer(text):
            if free(m.start(), m.end()) and not re.fullmatch(r"[\d.]+\w", m[1]):
                out.append(Ref("path", m[1], frozenset({path_key(m[1])}), m.start(), m.end()))
    return sorted((r for r in out if r.kind != "local"), key=lambda r: r.start)
