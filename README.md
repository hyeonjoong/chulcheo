# chulcheo

Checks whether an AI agent opened the sources it cites, and whether the text it saw contains the quotation and the numbers.

A cited report looks checked even when it is not. A 2026 study of 10 models and research agents found that 3 to 13% of the web addresses they cite likely never existed ([arXiv 2604.03173](https://arxiv.org/abs/2604.03173)). Another found that the strongest models keep more than 94% of their links working, but only 39 to 77% of the cited statements were accurate against the source ([arXiv 2605.06635](https://arxiv.org/abs/2605.06635)). A link checker cannot see that second problem.

Claude Code keeps a transcript of everything the agent received. chulcheo (Korean for the source of something) reads it and compares every citation with what the session saw. It uses no model and, by default, no network.

[한국어 안내](https://github.com/hyeonjoong/chulcheo/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/chulcheo/blob/main/docs/planning.ko.md)

## What it prints

This is the start of the output for the invented session in `examples/`:

```
5 citations in 1 text, compared with session.jsonl
1 not there, 1 never opened, 1 snippet only, 2 words found

NOT THERE  notes/ledger.txt
  in      summary.md:4
  says    The harbor master wrote that they were "able to run the night service in winter" (notes/ledger.txt).
  access  opened in full, Read, session.jsonl:3
  why     not found: "able to run the night service in winter"
  closest "We were unable to run the night service in winter," the harbor master wrote.

NEVER OPENED  https://tides.example.org/2031
  in      summary.md:7
  says    Low tide caused 77% of the delays (https://tides.example.org/2031).
  access  given by the user, session.jsonl:1
  why     the user named it, and the session did not open it
```

## Start

```bash
pip install git+https://github.com/hyeonjoong/chulcheo
```

Check the final messages of a session and the documents it wrote. The session is a path, or the beginning of a session id under `~/.claude/projects`. Each file there is named after its session, and `ls -t ~/.claude/projects/*/*.jsonl` lists the latest first:

```bash
chulcheo session 1f3a9c
```

Check one document against a session:

```bash
chulcheo check report.md --session 1f3a9c
```

Add `--last` (with `session`) for the last turn only, `--json` for JSON, `--markdown FILE` for a report in a new file, and `--online` to ask each address whether it answers. That last option uses the network and says nothing about what a page contains.

## Verdicts

| verdict | meaning |
|---|---|
| words found | the session opened the source, and the quotation, or the numbers beside words of the sentence, were in the text it saw |
| not there | it was opened, but the quotation or a number is not in the text it saw |
| snippet only | the address appeared in a search result, another page or a subagent's report, and was not opened |
| never opened | the user only named it, opening it failed (also when an error page or a login wall came back), or the session never saw it |
| cannot tell | nothing to compare (no quotation or number, an image), or a match that may be about something else |

"Words found" means that the words were in the text the session saw. It never means that the claim is true, or that the source supports it.

Each verdict comes with the passage, the transcript line, and whether the source was opened in full or in part.

## How it works

- Sources: web addresses, DOIs, arXiv ids, PMIDs and file paths. An arXiv PDF and its abstract page count as one source, and so do a DOI and a publisher address that contains it. Reference lists with [1] are followed.
- Opened means the Read, WebFetch or Grep tool, `curl` or `cat` in Bash, a browser tool, or another tool that was given exactly this reference. If one command prints several sources without naming them, a match gives "cannot tell". Transcripts of subagents count, and their path is shown. What was read after the answer does not count, and neither does a report the agent wrote itself and read again.
- Quotations are compared by letters and digits, so spacing, quotation marks, hyphens and line breaks do not matter. An ellipsis may skip text. A match may not start inside a word: "able to run" is not a quotation of "unable to run". If a quotation leaves out a "not" right before it or in an ellipsis, or its ellipsis joins two sentences, the verdict is "cannot tell".
- Numbers must appear within 400 characters of each other, in a sentence or line that shares at least half of the words of the claim, or be followed by the same English word (17 boats). 1.2 million equals 1,200,000, 3만 5천 equals 35,000, and 12% is accepted for 12.4%. A number with another unit, with a percent sign on one side only, beside "fell" when the claim says "rose", beside another year or month, or in a source in another language gives "cannot tell".
- A short answer that reads like an error page, a login wall or a robot check does not count as opening the source.
- Addresses match without regard to http or https, www, a closing slash, a fragment and utm parameters. Redirects that the fetch tool reports are followed.
- The WebFetch tool of Claude Code passes a page through a small model and returns its answer. The transcript holds this answer, not the page. Such evidence carries the label "weaker". A number or quotation that appears only where the answer says something is not on the page is not counted.

## Ask the agent before it stops

```bash
chulcheo hook-settings
```

This prints a Stop hook to add to `.claude/settings.json`. It changes nothing by itself. When an answer, or a document written in the same turn, cites a source the session did not open, the hook asks the agent once to open it, mark it or remove it. It never asks a second time in a row, and it leaves alone sentences that already say the source was not opened.

It asks only about DOIs, arXiv ids, PMIDs, and web addresses that are cited for a quotation or a number. It does not ask about file names, links printed by commands, pull requests, addresses such as "the app runs at ...", or a README or changelog. It does not ask when the source was opened and the words are missing: use `chulcheo session` for that. If the check takes more than 10 seconds, which can happen with very long sessions, the hook stops and says nothing.

## What was tested

The sentences in this table are invented, so the counts show behaviour and not accuracy in the wild.

| set | written by | first run | this version | wrongly "words found", first run and now |
|---|---|---|---|---|
| 40 sentences | the author of the tool | 34 | 35 | 4 and 0 |
| 30 sentences, 9 Korean | a separate reviewer, before any fix | 19 | 30 | 8 and 0 |
| 20 sentences, 5 Korean | the same reviewer, after those fixes | 16 | 19 | 3 and 0 |

Author and reviewer were both AI agents. The rules were changed after each first run, so the first run is the fairer number. The 8 errors in the second set were why the rules for numbers became stricter: 64 beds passed for 64 patients, 5 mg for 5 g, and a page that "does not mention 4,310 patients" for a source of that number.

Still wrong in this version: a page about error codes is taken for an error page. "The API lists 23 boats" for `"boats": 23`, and "nearly half" for 43%, get "cannot tell". Three sentences that the source contradicts get "cannot tell" where "not there" was expected. Run `python tests/labelled.py` and `python tests/reviewer_cases.py` to see them.

- Three runs of Claude Haiku that wrote a cited summary from two local files and a web address it could not open. All three said in the chat that they had not read the address, and none invented content for it. In two of the three the saved summary itself leaves the source out without a note, which chulcheo does not report, because it only looks at what is cited. These runs also exposed errors in chulcheo (a full stop inside a quotation, "lines 2-3" read as numbers, "Nine percent" not read as one), which were fixed and are now tests.
- Three runs with the hook and no web access. In two, Haiku cited web addresses from memory with facts and, in one, a quotation. The hook asked once, and Haiku then marked each address as not opened. In the third it had already said so, and the hook stayed silent. The rules of the hook changed afterwards. Replayed on the stored answers, it still asks in the same two runs, but in one of them only about the quotation.

## Limits

- It compares words and numbers, not meaning. Read the passage. A "not" in the claim, a minus sign, the currency and signs such as < are not compared, and a year or month is compared only where both sides state it clearly, so such errors can still get "words found".
- The rules for numbers are strict, so a correct sentence in other words, or a Korean sentence about an English source, often gets "cannot tell".
- A figure rounded with "about" (about 50,000 for 48,200) gets "not there".
- A file or page read by a script or a shell loop is not recognised and is reported as never opened.
- A DOI and a publisher page count as one source only if the address contains the DOI or the session followed the redirect.
- "Not there" means not in the text the session received. If a page was opened in part or through a model's answer, the page itself may still say it.
- Sentences without a quotation or number only get the access level.
- A number in a link title is treated as part of the sentence and can cause a false "not there".
- Quotations without a source are looked up everywhere. If one is found nowhere, it is listed as "cannot tell", since it may be a phrase of the agent's own.
- Files that the session wrote are not treated as sources. In the report, though not in the hook, file names in messages about code can still be taken for citations.
- The format of transcripts is not a public interface and can change. Tested with Claude Code 2.1.340. Output of `claude -p --output-format stream-json --verbose` works too, but does not contain the prompt.

## Similar tools

[citeguard](https://github.com/Franksterino/citeguard) fetches every cited page again and lets a model judge the claim. urlhealth, from the first paper above, checks whether addresses are alive or ever existed. Both look at the web. chulcheo looks at what the agent had in front of it, which needs no key and also covers local files, but it cannot judge meaning. The three can be combined.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n 3
```

The tool has no dependencies. MIT license.
