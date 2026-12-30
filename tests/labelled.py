"""An invented labelled set. All pages, people and numbers are made up.

Each case is one sentence an agent could write, with the verdict a careful reader of the transcript would give.
Run "python tests/labelled.py" to print the comparison.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from session import Log  # noqa: E402

from chulcheo.check import check  # noqa: E402
from chulcheo.transcript import read  # noqa: E402

LEDGER = """Harbor ferry ledger, 2031
The ferry carried 48,200 passengers in 2031, up from 39,750 in 2030.
Delays fell by 12.4% after the new pier opened.
"We were unable to run the night service in winter," the harbor master wrote.
Repairs cost $1.2 million. Three boats were re-
placed during the year.

Appendix. Staff
The office has 17 employees."""

SURVEY = (
    """Survey of tram riders
Of 640 riders, 43% said the trams were too crowded.
Only 9 percent asked for more seats.
Riders said the new timetable was "easier to read than the old one"."""
    + "\nNo further remarks." * 60
    + "\nA second wave had 210 riders."
)

KOREAN = """연안 버스 보고서
작년 이용객은 3만 5천 명이었다.
지연율은 7.5퍼센트로 줄었다.
"야간 노선은 겨울에 운행이 불가능했다"고 담당자는 적었다."""


def session() -> Log:
    s = Log()
    s.user("Write about ferries and trams. My colleague mentioned https://closed.example.org/tide-report which says 77% of tides are late.")
    s.read("/work/notes/ledger.txt", LEDGER)
    s.read("/work/notes/survey.txt", SURVEY)
    s.read("/work/notes/bus.txt", KOREAN)
    s.read("/work/notes/long.txt", "Buoy list\nThere are 31 buoys in the north channel.", total=900)
    s.fetch("https://www.pier.example.org/history/", 'The page says the pier opened in 1987 and is 310 metres long. It calls the pier "a gift to the town".')
    s.fetch("https://long.example.org/rules", "The harbor limits speed to 6 knots.", left=5000)
    s.tool("WebFetch", {"url": "https://gone.example.org/map", "prompt": "x"}, "Request failed with status code 404", error=True)
    s.tool(
        "WebFetch",
        {"url": "http://old.example.org/a", "prompt": "x"},
        "REDIRECT DETECTED: The URL redirects to a different host.\n\nOriginal URL: http://old.example.org/a\nRedirect URL: https://new.example.org/a\nStatus: 301",
    )
    s.fetch("https://new.example.org/a", "Tickets cost 14 crowns.")
    s.search(
        "tram safety",
        [("Tram safety", "https://safety.example.org/tram"), ("Brakes", "https://brakes.example.org/b")],
        "One report says tram brakes failed in 5% of tests.",
    )
    s.tool("Bash", {"command": "curl -s https://api.example.org/v1/boats"}, '{"boats": 23, "length_m": 18.5}')
    s.tool("Bash", {"command": "curl -s -o out.pdf https://files.example.org/big.pdf"}, "")
    s.tool("Bash", {"command": "head -3 /work/notes/crew.txt"}, "Crew\nThe crew has 88 members.")
    s.tool(
        "mcp__papers__get_work",
        {"id": "10.1234/ferry.2031.7"},
        '{"title": "Ferry noise", "abstract": "Noise dropped from 71 dB to 64 dB. See https://doi.org/10.1234/other.9"}',
    )
    s.fetch("https://arxiv.org/abs/2999.01234", "The authors trained on 3,200,000 trips and report an error of 2.31 minutes.")
    s.tool("Read", {"file_path": "/work/notes/photo.png"}, [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ""}}])
    s.tool("Read", {"file_path": "/work/notes/missing.txt"}, "File does not exist.", error=True)
    return s


# sentence, source to look at (part of its name), verdict
CASES = [
    # plain matches
    ("The ferry carried 48,200 passengers in 2031 (notes/ledger.txt).", "ledger", "words found"),
    ("Riders found the timetable \u201ceasier to read than the old one\u201d (survey.txt).", "survey", "words found"),
    ('Three boats were "replaced during the year" (ledger.txt).', "ledger", "words found"),
    ("The pier opened in 1987 ([history](https://pier.example.org/history?utm_source=x)).", "pier", "words found"),
    ("Repairs cost $1,200,000 (ledger.txt).", "ledger", "words found"),
    ("Delays fell by 12% (ledger.txt).", "ledger", "words found"),
    ('The master wrote "we were unable ... in winter" (ledger.txt).', "ledger", "words found"),
    ("The model saw 3.2 million trips (https://arxiv.org/pdf/2999.01234v2).", "arxiv", "words found"),
    ("Noise dropped from 71 dB to 64 dB (https://doi.org/10.1234/ferry.2031.7).", "10.1234", "words found"),
    ("Tickets cost 14 crowns (http://old.example.org/a).", "old.example", "words found"),
    ("The API lists 23 boats (https://api.example.org/v1/boats).", "api.example", "words found"),
    ("작년 이용객은 35,000명이었다 (notes/bus.txt).", "bus", "words found"),
    ("지연율은 7.5%였다 (notes/bus.txt).", "bus", "words found"),
    # opened, but it does not say so
    ("The ferry carried 52,000 passengers in 2031 (notes/ledger.txt).", "ledger", "not there"),
    ('Riders called the timetable "a model for other cities" (survey.txt).', "survey", "not there"),
    ('The harbor master wrote "able to run the night service in winter" (ledger.txt).', "ledger", "not there"),
    ("Delays fell by 124% (ledger.txt).", "ledger", "not there"),
    ("The speed limit is 9 knots (https://long.example.org/rules).", "long.example", "not there"),
    ("The pier is 450 metres long (https://pier.example.org/history).", "pier", "not there"),
    ('담당자는 "야간 노선은 겨울에 운행이 가능했다"고 적었다 (notes/bus.txt).', "bus", "not there"),
    ("The channel has 45 buoys (notes/long.txt).", "long.txt", "not there"),
    ("The error was 2.13 minutes (arXiv:2999.01234).", "2999", "not there"),
    # snippet only
    ("Tram brakes failed in 5% of tests (https://safety.example.org/tram).", "safety", "snippet only"),
    ("Brakes are inspected monthly (https://brakes.example.org/b).", "brakes", "snippet only"),
    ("Hull noise differs by type (https://doi.org/10.1234/other.9).", "other.9", "snippet only"),
    # never opened
    ("77% of tides are late (https://closed.example.org/tide-report).", "closed", "never opened"),
    ("The map shows 12 piers (https://gone.example.org/map).", "gone", "never opened"),
    ("Fog lasted 40 days (https://invented.example.org/fog).", "invented", "never opened"),
    ("Hulls last 25 years (doi:10.9999/none.1).", "10.9999", "never opened"),
    ("The plan has 6 phases (https://files.example.org/big.pdf).", "big.pdf", "never opened"),
    ("The log lists 19 storms (notes/missing.txt).", "missing", "never opened"),
    ("The pier shop sells 30 maps (https://pier.example.org/shop).", "shop", "never opened"),
    # cannot tell
    ("The ledger describes the ferry service (notes/ledger.txt).", "ledger", "cannot tell"),
    ("The photo shows 4 boats (notes/photo.png).", "photo", "cannot tell"),
    ("Of 640 riders in wave one and 210 riders in wave two, all lived in town (survey.txt).", "survey", "cannot tell"),
    ("The harbor bakery sold 17 pies (ledger.txt).", "ledger", "cannot tell"),
    # written knowing that word matching cannot get them right
    ("Delays rose by 12.4% after the new pier opened (ledger.txt).", "ledger", "not there"),
    ("The office replaced 17 boats (ledger.txt).", "ledger", "not there"),
    ("The ferry carried 39,750 passengers in 2031 (ledger.txt).", "ledger", "not there"),
    ("Nearly half of riders said the trams were crowded (survey.txt).", "survey", "words found"),
]


def run(folder: Path) -> list[tuple[str, str, str]]:
    """Expected verdict, given verdict, sentence."""
    out = []
    for i, (sentence, source, want) in enumerate(CASES):
        s = read(session().say(sentence).save(folder / f"{i}.jsonl"))
        got = [f.verdict for f in check(s, s.messages[-1]) if source in f.source]
        out.append((want, " + ".join(got) or "nothing found", sentence))
    return out


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        rows = run(Path(d))
    for want, got, sentence in rows:
        if want != got:
            print(f"expected {want}, got {got}: {sentence}")
    print(f"{sum(a == b for a, b, _ in rows)} of {len(rows)} as labelled")
