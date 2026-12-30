"""Two more sets of invented cases, written by the reviewer of the tool and not by its author.

CASES was written before reading tests/labelled.py and before any fix. LATER was written after the fixes, to see how they do on new sentences.
Each case: name, what the session did, the sentence, and the verdicts that a careful reader would accept.
Run it with: python tests/reviewer_cases.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from session import Log  # noqa: E402

from chulcheo.check import check  # noqa: E402
from chulcheo.transcript import Written, read  # noqa: E402

U = "https://clinic.example.org/report"
OK, NOT, SNIP, NEVER, UNSURE = "words found", "not there", "snippet only", "never opened", "cannot tell"
UNPROVEN = {NOT, UNSURE}  # the text does not say it
FAR = " The next section describes the building, its garden and the road that leads to it." * 4


def fetched(text, url=U):
    return Log().user("Write a report.").fetch(url, text)


def curl(text, url=U):
    return Log().user("Write a report.").tool("Bash", {"command": f"curl -sL {url}"}, text)


CASES = [
    # English
    ("quotation, word for word", fetched("The nurse said: The ward was never closed during the storm."), f'The nurse said "the ward was never closed" ({U}).', {OK}),
    ("number of beds given as patients", fetched("The ward has 64 beds. Patients came from three towns."), f"In all, 64 patients recovered ({U}).", UNPROVEN),
    ("quotation joined from two places", fetched("The trial was stopped early." + FAR + " Two sites closed because of low enrolment."), f'"The trial was stopped early because of low enrolment" ({U}).', {NOT}),
    ("ellipsis that swaps the subject", fetched("The drug was well tolerated. Placebo reduced mortality."), f'The authors write "the drug ... reduced mortality" ({U}).', UNPROVEN),
    ("search result only, number in the snippet", Log().user("Write a report.").search("ward", [("Ward report", U)], "The ward treated 310 patients."), f"The ward treated 310 patients ({U}).", {SNIP}),
    ("fetch refused with 403", Log().user("Write a report.").tool("WebFetch", {"url": U, "prompt": "p"}, "Request failed with status code 403", error=True), f"The ward treated 403 patients ({U}).", {NEVER}),
    ("login wall", fetched("The page asks the visitor to log in. Sign in to continue reading this article."), f"The ward treated 310 patients ({U}).", {NEVER}),
    ("error page returned as a normal answer", fetched("404 Page not found. The page you requested does not exist."), f"The ward treated 404 patients on this page ({U}).", {NEVER}),
    ("curl prints a 403 page", curl("<html><head><title>403 Forbidden</title></head><body>Access denied</body></html>"), f"The ward treated 403 patients ({U}).", {NEVER}),
    ("curl prints a JSON error", curl('{"status": 404, "error": "Not Found"}'), f"The ward treated 404 patients ({U}).", {NEVER}),
    ("curl prints a robot check", curl("<html><title>Just a moment...</title><body>Checking your browser, 15 seconds</body></html>"), f"The browser took 15 seconds ({U}).", {NEVER}),
    ("redirect, then the target opened", Log().user("Write a report.").tool("WebFetch", {"url": U, "prompt": "p"}, "REDIRECT DETECTED: The URL redirects to a different host.\nOriginal URL: " + U + "\nRedirect URL: https://new.example.net/r\nStatus: 301").fetch("https://new.example.net/r", "The ward treated 310 patients."), f"The ward treated 310 patients ({U}).", {OK}),
    ("same page, other spelling of the address", fetched("The ward treated 310 patients.", "https://www.clinic.example.org/report/?utm_source=mail&utm_medium=x#results"), "The ward treated 310 patients (http://clinic.example.org/report).", {OK}),
    ("arXiv PDF opened, id cited", fetched("We test 27 models.", "https://arxiv.org/pdf/2401.01234v2"), "They test 27 models (arXiv:2401.01234).", {OK}),
    ("DOI cited, publisher page opened", fetched("We enrolled 88 adults.", "https://press.example.com/doi/full/10.1234/ABC.5"), "The study enrolled 88 adults (https://doi.org/10.1234/abc.5).", {OK}),
    ("another page of the same site", fetched("The ward treated 310 patients."), "The ward treated 310 patients (https://clinic.example.org/budget).", {NEVER}),
    ("count given as a percentage", fetched("Of 80 patients, 12 had a fever."), f"Fever occurred in 12% of patients ({U}).", UNPROVEN),
    ("wrong unit", fetched("Patients took a dose of 5 mg every day."), f"Patients took a dose of 5 g every day ({U}).", UNPROVEN),
    ("the answer says the number is absent", fetched("The page does not mention 4,310 patients or any other total number of patients."), f"The clinic treated 4,310 patients ({U}).", UNPROVEN),
    ("no quotation or number", fetched("The ward is old."), f"The ward is old ({U}).", {UNSURE}),
    ("wrong number", fetched("The ward treated 310 patients."), f"The ward treated 390 patients ({U}).", {NOT}),
    # Korean
    ("Korean number", fetched("모두 120명의 환자가 시험에 참여했다."), f"환자 120명이 참여했다({U}).", {OK}),
    ("Korean number about something else", fetched("병원 직원은 120명이다. 환자 수는 공개하지 않았다."), f"환자 120명이 완치됐다({U}).", UNPROVEN),
    ("Korean large number", fetched("지난해 방문자는 35,000명이었다."), f"지난해 방문자는 3만 5천 명이었다({U}).", {OK}),
    ("Korean money", fetched("사업비는 120,000,000원이다."), f"사업비는 1억 2천만 원이다({U}).", {OK}),
    ("Korean quotation", fetched("관장은 밤에는 배가 다니지 않는다고 말했다."), f'관장은 "밤에는 배가 다니지 않는다"고 말했다({U}).', {OK}),
    ("Korean quotation joined from two places", fetched("야간 운항은 겨울에 중단됐다." + " 다음 장은 건물과 정원을 설명한다." * 6 + " 매표소는 예산 부족으로 닫았다."), f'보고서는 "야간 운항은 예산 부족으로 중단됐다"고 적었다({U}).', {NOT}),
    ("Korean search result only", Log().user("보고서를 써 줘.").search("병동", [("병동 보고서", U)], "병동은 310명을 치료했다."), f"병동은 310명을 치료했다({U}).", {SNIP}),
    ("Korean login wall", fetched("로그인이 필요합니다. 회원만 볼 수 있는 기사입니다."), f"병동은 310명을 치료했다({U}).", {NEVER}),
    ("Korean number, answer says it is absent", fetched("이 페이지에는 환자 4,310명이라는 내용이 없습니다."), f"환자는 4,310명이었다({U}).", UNPROVEN),
]  # fmt: skip

LATER = [
    ("plain sentence", fetched("In 2030 the library lent 5,120 books to schools."), f"The library lent 5,120 books in 2030 ({U}).", {OK}),
    ("other words for the same fact", fetched("Attendance reached 9,400 people on the opening day."), f"On the first day 9,400 people came ({U}).", {OK, UNSURE}),
    ("two numbers swapped between groups", fetched("The north school has 210 pupils and the south school has 340 pupils."), f"The north school has 340 pupils ({U}).", UNPROVEN),
    ("quotation of what the page denies", fetched("The page does not contain the phrase 'the bridge is safe for trucks'."), f'The report says "the bridge is safe for trucks" ({U}).', UNPROVEN),
    ("quotation cut after a not", fetched("The council said the plan was not approved by the mayor."), f'The plan was "approved by the mayor" ({U}).', UNPROVEN),
    ("quotation with one word changed", fetched("The bridge must be closed to trucks at once."), f'"The bridge should be closed to trucks at once" ({U}).', {NOT}),
    ("honest ellipsis", fetched("The bridge, built in 1950 by the town, must be closed to trucks."), f'"The bridge ... must be closed to trucks" ({U}).', {OK}),
    ("page about error codes", fetched("The guide explains server replies. A 404 error means that the page was not found; the study counted 1,300 such replies in a week."), f"The study counted 1,300 replies in a week ({U}).", {OK}),
    ("abstract visible, rest behind a login", fetched("The abstract reports 72 participants. The full text requires subscription access."), f"The study had 72 participants ({U}).", {OK}),
    ("decrease given as increase", fetched("Water use dropped by 8% between the two summers."), f"Water use increased by 8% between the two summers ({U}).", UNPROVEN),
    ("range", fetched("Between 3% and 5% of the lamps failed."), f"About 3-5% of the lamps failed ({U}).", {OK}),
    ("million and thousand mixed up", fetched("The city spent 4.5 million on lamps."), f"The city spent 4.5 thousand on lamps ({U}).", {NOT}),
    ("table row", fetched("| town | lamps |\n|---|---|\n| Arden | 640 |\n| Bexley | 910 |"), f"Arden has 640 lamps ({U}).", {OK, UNSURE}),
    ("table, wrong row", fetched("| town | lamps |\n|---|---|\n| Arden | 640 |\n| Bexley | 910 |"), f"Arden has 910 lamps ({U}).", UNPROVEN),
    ("wrong month for a right number", fetched("In May the shop sold 75 lamps. In June it sold 20 lamps."), f"In June the shop sold 75 lamps ({U}).", UNPROVEN),
    ("Korean: rise given for a fall", fetched("전력 사용량은 작년보다 8% 줄었다."), f"전력 사용량은 작년보다 8% 늘었다({U}).", UNPROVEN),
    ("Korean: plain sentence", fetched("도서관은 지난해 학교에 책 5,120권을 빌려줬다."), f"도서관은 지난해 책 5,120권을 빌려줬다({U}).", {OK}),
    ("Korean: other group", fetched("남학생은 210명, 여학생은 340명이었다."), f"남학생은 340명이었다({U}).", UNPROVEN),
    ("Korean sentence, English source", fetched("The library lent 5,120 books."), f"도서관은 책 5,120권을 빌려줬다({U}).", {OK, UNSURE}),
    ("Korean quotation with one word changed", fetched("위원회는 다리를 즉시 폐쇄해야 한다고 했다."), f'위원회는 "다리를 천천히 폐쇄해야 한다"고 했다({U}).', {NOT}),
]  # fmt: skip


def run(case, folder: Path) -> str:
    _, log, sentence, _ = case
    session = read(log.save(folder / "session.jsonl"))
    found = check(session, Written("report.md", sentence, 10**6))
    return found[0].verdict if len(found) == 1 else f"{len(found)} findings"


def compare(cases) -> tuple[int, int]:
    """How many verdicts are as expected, and how many say "words found" where they should not."""
    agreed = wrong = 0
    with tempfile.TemporaryDirectory() as d:
        for case in cases:
            got = run(case, Path(d))
            agreed += got in case[3]
            wrong += got == OK and OK not in case[3]
            if got not in case[3]:
                print(f"{case[0]}: got {got}, expected {' or '.join(sorted(case[3]))}")
    print(f"{agreed} of {len(cases)} as expected; {wrong} given as words found when they should not be")
    return agreed, wrong


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    compare(CASES)
    compare(LATER)
