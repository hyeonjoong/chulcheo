# Changelog

## 0.1.2 (2026-12-30)

- The Stop hook ended with an error message when its input was empty, broken or not UTF-8, or when the session file did not exist. It now lets the agent stop and says nothing.

## 0.1.1 (2026-12-30)

- Wrong result: a right number with the wrong year or month got "words found" (39,750 in 2031, where the source gives it for 2030). It now gets "cannot tell" when both sides say clearly which year or month they mean, also in tables and in Korean.
- Wrong result: when one command printed several sources (`cat a.txt b.txt`), the text of one counted for the other. Output that names its files is now split, and otherwise the verdict is "cannot tell".
- Wrong result: sources read with `2>/dev/null`, `timeout`, `sudo` or `wget -O -` were reported as never opened, and the hook could ask about them.
- Wrong result: a file name that `grep` searched for counted as an opened file.
- Korean documents saved in decomposed letters, as some macOS programs do, are compared correctly.
- README: how to find a session id, and more limits.

## 0.1.0 (2026-12-30)

- First version: `session`, `check`, `hook`, `hook-settings`, JSON and Markdown reports, optional `--online`.
