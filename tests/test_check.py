import json
import os
import subprocess
import sys

import pytest
from labelled import CASES, run
from reviewer_cases import CASES as CASES_2
from reviewer_cases import LATER, compare
from session import Log

from chulcheo import cli
from chulcheo.check import check, claims_in, documents
from chulcheo.hook import answer
from chulcheo.online import look_up
from chulcheo.transcript import SessionError, Written, _split, locate, read

URL = "https://harbor.example.org/boats"


def findings(log, tmp_path, name="s.jsonl"):
    s = read(log.save(tmp_path / name))
    return [f for d in documents(s) for f in check(s, d)]


def test_labelled_set(tmp_path):
    rows = run(tmp_path)
    wrong = [s for want, got, s in rows if want != got]
    assert len(rows) == len(CASES) == 40
    # README explains these. None of them is given as words found.
    assert "words found" not in [got for want, got, _ in rows if want != got]
    assert wrong == [
        "The API lists 23 boats (https://api.example.org/v1/boats).",
        "Delays rose by 12.4% after the new pier opened (ledger.txt).",
        "The office replaced 17 boats (ledger.txt).",
        "The ferry carried 39,750 passengers in 2031 (ledger.txt).",
        "Nearly half of riders said the trams were crowded (survey.txt).",
    ]


def test_access_levels(tmp_path):
    log = Log().user("Use https://told.example.org/x").read("/w/a.txt", "The boat has 9 oars.", total=50).read("/w/b.txt", "The boat has 9 oars.")
    log.say("Boat has 9 oars (a.txt). Boat has 9 oars (b.txt). Boat has 9 oars (https://told.example.org/x). Boat has 9 oars (https://new.example.org/x).")
    got = [(f.source, f.verdict, f.access) for f in findings(log, tmp_path)]
    assert got == [
        ("a.txt", "words found", "opened in part"),
        ("b.txt", "words found", "opened in full"),
        ("https://told.example.org/x", "never opened", "given by the user"),
        ("https://new.example.org/x", "never opened", "never seen"),
    ]


def test_partial_reads_add_up(tmp_path):
    log = Log().user("x").read("/w/a.txt", "one\ntwo", 1, 4).read("/w/a.txt", "three\nThe boat has 9 oars", 3, 4).say("The boat has 9 oars (a.txt).")
    assert findings(log, tmp_path)[0].access == "opened in full"


def test_fetch_answers_are_labelled_as_written_by_a_model(tmp_path, capsys):
    log = Log().user("x").fetch(URL, "The harbor has 12 boats.", left=700).say(f"The harbor has 12 boats ({URL}).")
    f = findings(log, tmp_path)[0]
    assert (f.verdict, f.access, f.by_model) == ("words found", "opened in part", True)
    assert cli.main(["session", str(tmp_path / "s.jsonl")]) == 0
    out = capsys.readouterr().out
    assert "1 citation in 1 text, compared with s.jsonl\n1 words found" in out
    assert "summary written by another model" in out
    assert "found   The harbor has 12 boats." in out


def test_what_is_read_after_the_answer_does_not_count(tmp_path):
    log = Log().user("x").say(f"The harbor has 12 boats ({URL}).").user("check it").fetch(URL, "The harbor has 12 boats.").say("Done.")
    assert findings(log, tmp_path)[0].verdict == "never opened"


def test_reading_your_own_report_is_no_evidence(tmp_path):
    text = 'The master said "nobody sails in fog here".'
    log = Log().user("x").tool("Write", {"file_path": "/w/report.md", "content": text}, "ok").read("/w/report.md", text)
    log.tool("Bash", {"command": "cat /w/report.md"}, text).say("Saved to report.md.")
    got = findings(log, tmp_path)
    assert [(f.kind, f.verdict) for f in got] == [("quotation", "cannot tell")]


def test_written_files_and_edits_are_checked(tmp_path):
    log = Log().user("x").fetch(URL, "The harbor has 12 boats.")
    log.tool("Write", {"file_path": "/w/r.md", "content": f"The harbor has 13 boats ({URL})."}, "ok")
    log.tool("Edit", {"file_path": "/w/r.md", "old_string": "13", "new_string": "14"}, "ok").say("Done.")
    f = findings(log, tmp_path)[0]
    assert (f.verdict, f.why, f.where) == ("not there", "not found: 14", "/w/r.md:1")


def test_subagent_sources_count_with_their_path(tmp_path):
    main = Log().user("x")
    sub = Log()
    sub.n = 5
    sub.user("look").fetch(URL, "The harbor has 12 boats.")
    sub.save(tmp_path / "s" / "subagents" / "agent-1.jsonl")
    main.n = 20
    main.tool("Agent", {"prompt": "look"}, [{"type": "text", "text": f"See {URL} and https://other.example.org/z"}])
    main.say(f"The harbor has 12 boats ({URL}). It has 3 docks (https://other.example.org/z).")
    a, b = findings(main, tmp_path)
    assert (a.verdict, a.seen_in) == ("words found", "s/subagents/agent-1.jsonl:3")
    assert (b.verdict, "a subagent's report" in b.why) == ("snippet only", True)


def test_swapped_sources_in_one_sentence(tmp_path):
    log = Log().user("x").read("/w/a.txt", "The pier has 12 boats.").read("/w/b.txt", "The dock has 30 boats.")
    log.say("The pier has 30 boats (a.txt) and the dock has 12 boats (b.txt).")
    got = findings(log, tmp_path)
    assert [f.verdict for f in got] == ["cannot tell", "cannot tell"]
    assert "30 is not in this source, but it is in b.txt" in got[0].why


def test_reference_list(tmp_path):
    log = Log().user("x").fetch(URL, "The harbor has 12 boats.")
    log.say(f"The harbor has 12 boats [1]. It has 40 cranes [2].\n\n[1] {URL}\n[2] https://none.example.org/c")
    assert [(f.verdict, f.asked) for f in findings(log, tmp_path)] == [("words found", ["12"]), ("never opened", ["40"])]


def test_numbered_sentences_are_not_a_reference_list(tmp_path):
    log = (
        Log()
        .user("x")
        .fetch(URL, "The harbor has 12 boats.")
        .say(f"1. The harbor has 12 boats ({URL}).\n2. The harbor has 13 boats ({URL}).\n- [x] The harbor has 14 boats ({URL}).")
    )
    assert [f.verdict for f in findings(log, tmp_path)] == ["words found", "not there", "not there"]


def test_a_page_saved_first_and_read_later(tmp_path):
    log = Log().user("x").tool("Bash", {"command": f"curl -s {URL} -o /w/page.html"}, "").read("/w/page.html", "The harbor has 12 boats.")
    log.tool("Bash", {"command": "curl -s https://b.example.org/n > n.txt"}, "").tool("Bash", {"command": "cat n.txt"}, "The bay has 5 cranes.")
    log.say(f"The harbor has 12 boats ({URL}). The bay has 5 cranes (https://b.example.org/n).")
    assert [f.verdict for f in findings(log, tmp_path)] == ["words found", "words found"]


def test_browser_pages(tmp_path):
    log = Log().user("x").tool("mcp__browser__navigate", {"url": URL}, "Navigated").tool("mcp__browser__get_page_text", {}, "The harbor has 12 boats.")
    log.tool("mcp__browser__navigate", {"url": "https://b.example.org/n"}, "Navigated")
    log.say(f"The harbor has 12 boats ({URL}). The bay has 5 cranes (https://b.example.org/n).")
    assert [f.verdict for f in findings(log, tmp_path)] == ["words found", "cannot tell"]


def test_terminal_codes_are_not_printed(tmp_path, capsys):
    p = Log().user("x").fetch(URL, "The harbor has \x1b[31m12 boats.").say(f"The harbor has 12 boats ({URL}).").save(tmp_path / "s.jsonl")
    assert cli.main(["session", str(p)]) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_large_input_is_quick(tmp_path):
    import time

    log = Log().user("x").read("/w/a.txt", "aB3/+" * 100_000 + "\nThe harbor has 12 boats.\n" + "7 1,000 x. " * 20_000)
    log.tool("Bash", {"command": "echo " + "aB3/+" * 100_000}, "aB3/+" * 100_000).say(
        'The harbor has 12 boats and "nothing like this here" (a.txt). ' + "aB3/+" * 50_000
    )
    start = time.time()
    assert findings(log, tmp_path)[0].why == 'not found: "nothing like this here"'
    assert time.time() - start < 15


def test_citation_after_the_full_stop_and_block_quotation():
    c = claims_in('He said "we sail at dawn." (a.txt)\n\n> The boats were late\n> all winter long.\n\nSource: b.txt')
    assert [(r.shown, p.strip()) for x in c for r, p in zip(x.refs, x.parts.values(), strict=True)][0] == ("a.txt", 'He said "we sail at dawn."')
    assert '"The boats were late all winter long."' in c[1].parts[0]
    assert claims_in("```\ncurl https://example.org/x\n```") == []


def test_marked_sentences(tmp_path):
    log = Log().user("x").say("I could not open https://a.example.org/x. Boats were found to sink at https://b.example.org/y.")
    assert [f.marked for f in findings(log, tmp_path)] == [True, False]


def event(path, message, **more):
    return {"hook_event_name": "Stop", "transcript_path": str(path), "last_assistant_message": message, "stop_hook_active": False} | more


def test_hook_asks_once(tmp_path):
    p = Log().user("x").fetch(URL, "The harbor has 12 boats.").save(tmp_path / "s.jsonl")
    bad = "The bay has 40 cranes (https://none.example.org/c)."
    out = answer(event(p, bad))
    assert out["decision"] == "block"
    assert "- https://none.example.org/c (your answer:1): the session never saw this source" in out["reason"]
    assert answer(event(p, bad, stop_hook_active=True)) == {}
    assert answer(event(p, f"The harbor has 12 boats ({URL}).")) == {}
    assert answer(event(p, "The bay has 40 cranes (https://none.example.org/c, not opened).")) == {}
    assert answer(event(p, "I changed 3 lines in src/app.py.")) == {}
    assert answer(event(p, "I changed 3 lines in docs/guide.md.")) == {}
    assert answer(event(p, "The bay has 40 cranes (docs/guide.md).")) == {}


QUIET = [
    "Fixed the 3 failing tests in `src/app.py` and docs/guide.md:42. All 57 tests pass.",
    "Opened PR [#12](https://github.com/me/app/pull/12) with 3 commits.",
    "The app runs at https://my-app-3.example.net and answers in 120 ms.",
    "Get a key at https://console.example.com/keys (it takes 2 minutes), then set API_KEY.",
    "I changed 4 lines in config.yaml (see CHANGELOG.md).",
    'README.md now says "install it with pip install app" and lists 5 commands (docs/a.md).',
    "The endpoint (https://api.example.com/v1/users) now returns 20 rows.",
    "\uc124\uc815 \ud30c\uc77c(config/settings.json)\uc5d0\uc11c \uc2dc\uac04 \uc81c\ud55c\uc744 30\ucd08\ub85c \ubc14\uafe8\uc2b5\ub2c8\ub2e4.",
    "See https://docs.example.org/library/re.html for the flags.",
]


@pytest.mark.parametrize("message", QUIET)
def test_hook_is_quiet_about_ordinary_work(tmp_path, message):
    shown = "https://github.com/me/app/pull/12\nhttps://my-app-3.example.net https://api.example.com/v1/users"
    p = Log().user("fix the tests").tool("Bash", {"command": "gh pr create"}, shown).save(tmp_path / "s.jsonl")
    assert answer(event(p, message)) == {}


def test_hook_asks_about_search_results_and_papers(tmp_path):
    p = Log().user("x").search("docks", [("Docks", "https://docks.example.org/a")], "There are 30 docks.").save(tmp_path / "s.jsonl")
    for bad in ("There are 30 docks (https://docks.example.org/a).", "There are 40 cranes. https://cranes.example.org/a", "As shown in arXiv:2999.01234, boats sink.", "Boats sink (doi:10.1234/z)."):
        assert answer(event(p, bad))["decision"] == "block"


def test_hook_counts_what_a_subagent_opened(tmp_path):
    p = Log().user("x").save(tmp_path / "s.jsonl")
    text = f"The harbor has 12 boats ({URL})."
    assert answer(event(p, text))["decision"] == "block"
    Log().user("look").fetch(URL, "The harbor has 12 boats.").save(tmp_path / "s" / "subagents" / "agent-1.jsonl")
    assert answer(event(p, text)) == {}


def test_hook_does_not_ask_about_a_readme_it_wrote(tmp_path):
    text = "It needs Python 3.11 ([download](https://python.example.org/get))."
    for name, asks in (("README.md", False), ("README.ko.md", False), ("report.md", True), ("security-report.md", True)):
        p = Log().user("x").tool("Write", {"file_path": f"/w/{name}", "content": text}, "ok").save(tmp_path / f"{name}.jsonl")
        assert bool(answer(event(p, "Done."))) is asks


def test_hook_gives_up_silently_after_its_time_limit(tmp_path, monkeypatch, capsysbinary):
    import io
    from types import SimpleNamespace

    from chulcheo import hook

    p = Log().user("x").save(tmp_path / "s.jsonl")
    data = json.dumps(event(p, "It has 4 docks (https://n.example.org/c).")).encode()
    monkeypatch.setattr(hook, "LIMIT", 0.001)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(data)))
    assert hook.main() == 0
    assert capsysbinary.readouterr() == (b"", b"")


def test_reviewer_sets(capsys):
    assert compare(CASES_2) == (30, 0)
    # A page about error codes is taken for an error page. README names it.
    assert compare(LATER) == (19, 0)
    assert [line.partition(":")[0] for line in capsys.readouterr().out.splitlines() if ": got" in line] == [
        "page about error codes",
    ]


@pytest.mark.parametrize(
    "answer_text",
    [
        "<html><head><title>Just a moment...</title></head></html>",
        '{"message": "Not Found", "status": "404"}',
        "HTTP/2 301\nlocation: /b\n\nHTTP/2 404\n\n<p>nothing here, 12 boats</p>",
        "Please log in to view this page with 12 boats.",
    ],
)
def test_error_pages_and_login_walls_are_not_sources(tmp_path, answer_text):
    log = Log().user("x").tool("Bash", {"command": f"curl -sL {URL}"}, answer_text).say(f"The harbor has 12 boats ({URL}).")
    f = findings(log, tmp_path)[0]
    assert (f.verdict, f.access) == ("never opened", "tried and failed")
    assert "an error page or a login wall came back" in f.why


def test_long_page_that_mentions_a_login_is_a_source(tmp_path):
    page = "The harbor has 12 boats. " + "The pier is open to all who like the sea. " * 20 + "Please log in to comment."
    log = Log().user("x").tool("Bash", {"command": f"curl -sL {URL}"}, page).say(f"The harbor has 12 boats ({URL}).")
    assert findings(log, tmp_path)[0].verdict == "words found"


def test_two_redirects_in_a_row(tmp_path):
    a, b, c = "http://a.example.org/x", "https://b.example.org/x", "https://c.example.org/x"
    log = Log().user("x")
    for old, new in ((b, c), (a, b)):
        log.tool("WebFetch", {"url": old, "prompt": "p"}, f"REDIRECT DETECTED: other host.\nOriginal URL: {old}\nRedirect URL: {new}\nStatus: 301")
    log.fetch(c, "The harbor has 12 boats.").say(f"The harbor has 12 boats ({a}).")
    assert findings(log, tmp_path)[0].verdict == "words found"


def test_searching_for_an_id_does_not_open_it(tmp_path):
    for name, verdict in (("mcp__bio-research_papers__search_works", "snippet only"), ("mcp__bio-research_papers__get_full_text", "words found")):
        log = Log().user("x").tool(name, {"query": "10.1234/z"}, "The harbor has 12 boats. doi:10.1234/z").say("The harbor has 12 boats (doi:10.1234/z).")
        assert [f.verdict for f in findings(log, tmp_path)] == [verdict]


def test_unclosed_here_documents_are_quick():
    import time

    start = time.time()
    _split("cat <<EOF\n" * 100_000)
    assert _split("cat <<'EOF' > a.md\nhttps://x.example.org | tee b\nEOF\ncat c.md") == [["cat", ">", "a.md"], ["cat", "c.md"]]
    assert time.time() - start < 10


def test_hook_feedback_is_not_the_user(tmp_path):
    log = (
        Log()
        .user("x")
        .say("See https://none.example.org/c.")
        .user("Stop hook feedback:\nhttps://none.example.org/c")
        .say("It has 4 docks (https://none.example.org/c).")
    )
    assert [f.access for f in findings(log, tmp_path)] == ["never seen"]


def test_hook_process_ignores_planted_modules(tmp_path):
    p = Log().user("x").save(tmp_path / "s.jsonl")
    (tmp_path / "json.py").write_text("raise SystemExit('planted')", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-P", "-m", "chulcheo", "hook"],
        input=json.dumps(event(p, "It has 4 docks (https://n.example.org/c).")),
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
    )
    assert (r.returncode, json.loads(r.stdout)["decision"]) == (0, "block")
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    r = subprocess.run([sys.executable, "-P", "-m", "chulcheo", "hook"], input=json.dumps(event(empty, "x")), cwd=tmp_path, capture_output=True, encoding="utf-8")
    assert (r.returncode, r.stdout) == (1, "")
    assert "did not check" in r.stderr


def test_check_command_json_and_markdown(tmp_path, capsys):
    p = Log().user("x").fetch(URL, "The harbor has 12 boats.").save(tmp_path / "s.jsonl")
    doc = tmp_path / "doc one.md"
    doc.write_text(f"The harbor has 15 boats ({URL}).\n", encoding="utf-8")
    assert cli.main(["check", str(doc), "--session", str(p), "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["summary"] == {"not there": 1, "never opened": 0, "snippet only": 0, "cannot tell": 0, "words found": 0}
    assert (d["findings"][0]["why"], d["findings"][0]["where"]) == ("not found: 15", "doc one.md:1")
    out = tmp_path / "r.md"
    assert cli.main(["check", str(doc), "--session", str(p), "--markdown", str(out)]) == 0
    assert "| not there | opened, but the quotation or number is not in the text seen | 1 |" in out.read_text(encoding="utf-8")
    assert cli.main(["check", str(doc), "--session", str(p), "--markdown", str(out)]) == 2
    assert "was not changed" in capsys.readouterr().err


def test_html_document(tmp_path, capsys):
    p = Log().user("x").fetch(URL, "The harbor has 12 boats.").save(tmp_path / "s.jsonl")
    doc = tmp_path / "d.html"
    doc.write_text(f'<p class="a b c d">The harbor has <b>12</b> boats (<a href="{URL}">site</a>).</p>', encoding="utf-8")
    assert cli.main(["check", str(doc), "--session", str(p)]) == 0
    assert "1 citation in 1 text, compared with s.jsonl\n1 words found" in capsys.readouterr().out


def test_bad_input(tmp_path, capsys):
    empty = tmp_path / "e.jsonl"
    empty.write_text("", encoding="utf-8")
    other = tmp_path / "o.jsonl"
    other.write_text('{"a": 1}\nbroken\n[1]\n', encoding="utf-8")
    for p in (empty, other, tmp_path / "none.jsonl"):
        assert cli.main(["session", str(p)]) == 2
    err = capsys.readouterr().err
    assert "holds no session records" in err
    assert "does not look like a Claude Code session" in err
    assert "No session file" in err


def test_locate_by_id(tmp_path):
    for n in ("abc-1", "abc-2", "xyz-1"):
        Log().user("x").save(tmp_path / ".claude" / "projects" / "p" / f"{n}.jsonl")
    assert locate("xyz", tmp_path).name == "xyz-1.jsonl"
    with pytest.raises(SessionError, match="2 sessions start with abc"):
        locate("abc", tmp_path)


def test_online_only_adds_whether_it_answers(tmp_path):
    fs = findings(Log().user("x").say("Boats (https://a.example.org/x) sink (doi:10.1234/z)."), tmp_path)
    asked = []
    look_up(fs, lambda u: asked.append(u) or "answers with status 200")
    assert asked == ["https://a.example.org/x", "https://doi.org/10.1234/z"]
    assert [(f.verdict, f.online) for f in fs] == [("never opened", "answers with status 200")] * 2


def test_example_report_is_current(capsys):
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")
    assert cli.main(["check", os.path.join(here, "summary.md"), "--session", os.path.join(here, "session.jsonl")]) == 0
    with open(os.path.join(here, "output.txt"), encoding="utf-8") as f:
        assert capsys.readouterr().out == f.read()


def test_one_command_that_prints_two_sources(tmp_path):
    both = "The oven has 14 trays.\nThe shop has 22 chairs."
    log = Log().user("x").tool("Bash", {"command": "cat a.txt b.txt"}, both).tool("Bash", {"command": f"curl -s {URL}; curl -s https://b.example.org/n"}, both)
    log.say(f"The shop has 22 chairs (a.txt). The oven has 14 trays (https://b.example.org/n). The shop has 23 chairs ({URL}).")
    got = findings(log, tmp_path)
    assert [f.verdict for f in got] == ["cannot tell", "cannot tell", "not there"]
    assert "printed several sources" in got[0].why


def test_output_that_names_its_files_is_split(tmp_path):
    log = Log().user("x").tool("Bash", {"command": "grep -n chairs a.txt b.txt"}, "a.txt:3:The shop has 21 chairs.\nb.txt:1:The shop has 22 chairs.")
    log.tool("Bash", {"command": "head -5 c.txt d.txt"}, "==> c.txt <==\nThe oven has 14 trays.\n\n==> d.txt <==\nThe oven is old.")
    log.say("The shop has 22 chairs (a.txt). The shop has 22 chairs (b.txt). The oven has 14 trays (c.txt). The oven has 14 trays (d.txt).")
    assert [f.verdict for f in findings(log, tmp_path)] == ["not there", "words found", "words found", "not there"]


@pytest.mark.parametrize(
    "command,verdict",
    [
        ("cat a.txt 2>/dev/null", "words found"),
        ("cat a.txt 2> errors.log | head -50", "words found"),
        ("timeout 5 cat a.txt", "words found"),
        ("curl -s URL 2>/dev/null", "words found"),
        ("wget -q -O - URL", "words found"),
        ("curl -s URL > /dev/null", "never opened"),
        ("grep -n 'a.txt' b.txt", "never opened"),  # looked for, not opened
    ],
)
def test_shell_commands(tmp_path, command, verdict):
    source = URL if "URL" in command else "a.txt"
    log = Log().user("x").tool("Bash", {"command": command.replace("URL", URL)}, "The shop has 22 chairs.").say(f"The shop has 22 chairs ({source}).")
    assert [f.verdict for f in findings(log, tmp_path)] == [verdict]


def test_korean_document_written_in_parts(tmp_path):
    import unicodedata

    log = Log().user("x").read("/w/a.txt", "\uc791\ub144 \uc2b9\uac1d\uc740 120\uba85\uc774\uc5c8\ub2e4.")
    s = read(log.save(tmp_path / "s.jsonl"))
    text = unicodedata.normalize("NFD", "\uc791\ub144 \uc2b9\uac1d\uc740 120\uba85\uc774\uc5c8\ub2e4 (a.txt).")
    assert [f.verdict for f in check(s, Written("r.md", text, 10**6))] == ["words found"]


@pytest.mark.parametrize(
    "given",
    [
        b"",
        b'{"hook_event_name": "Stop"',
        b'{"cwd": "\xff\xfe"}',
        b'{"hook_event_name": "Stop", "transcript_path": "nowhere.jsonl", "last_assistant_message": "See https://none.example.org/c."}',
    ],
    ids=["empty", "broken", "not UTF-8", "no transcript"],
)
def test_hook_says_nothing_when_there_is_nothing_to_check(tmp_path, given):
    r = subprocess.run([sys.executable, "-m", "chulcheo", "hook"], input=given, capture_output=True, cwd=tmp_path, timeout=60)
    assert (r.returncode, r.stdout, r.stderr) == (0, b"", b"")
