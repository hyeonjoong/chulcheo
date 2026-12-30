"""Optional: does an address answer? Nothing is said about what the page contains."""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable

from .check import Finding


def address(f: Finding) -> str:
    v = f.source
    if f.kind == "url":
        return v
    if f.kind == "doi":
        return "https://doi.org/" + v[v.index("10.") :]
    if f.kind == "arxiv":
        return "https://arxiv.org/abs/" + v.replace(" ", ":").rpartition(":")[2]
    if f.kind == "pmid":
        return "https://pubmed.ncbi.nlm.nih.gov/" + "".join(c for c in v if c.isdigit()) + "/"
    return ""


def ask(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; link check)"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return f"answers with status {r.status}"
    except urllib.error.HTTPError as e:
        refused = " (many sites refuse programs, so this does not prove that the page is missing)" if e.code in (401, 403, 405, 429) else ""
        return f"answers with status {e.code}{refused}"
    except (OSError, ValueError) as e:
        return f"no answer: {getattr(e, 'reason', e)}"


def look_up(findings: list[Finding], get: Callable[[str], str] = ask) -> None:
    known: dict[str, str] = {}
    for f in findings:
        if url := address(f):
            if url not in known:
                known[url] = get(url)
            f.online = known[url]
