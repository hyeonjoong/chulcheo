"""Write examples/session.jsonl. The harbor, its pages and its numbers are invented."""

from pathlib import Path

from session import Log

s = Log()
s.user("Write a short cited summary of the Wellmark ferry. There is also a tide report at https://tides.example.org/2031.")
s.read(
    "/work/notes/ledger.txt",
    'Ferry ledger 2031\nThe ferry carried 48,200 passengers in 2031.\n"We were unable to run the night service in winter," the harbor master wrote.',
)
s.search(
    "Wellmark pier",
    [("Pier history", "https://pier.example.org/history"), ("Pier shop", "https://pier.example.org/shop")],
    "The pier shop sells 30 kinds of maps.",
)
s.fetch("https://pier.example.org/history", "The page says the pier opened in 1987 and is 310 metres long.")
s.say("The summary is in summary.md.")
s.save(Path(__file__).parent.parent / "examples" / "session.jsonl")
