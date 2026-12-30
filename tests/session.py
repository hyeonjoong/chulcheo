"""Build invented Claude Code sessions in the shape of real transcripts."""

import json
from pathlib import Path


class Log:
    def __init__(self):
        self.rows = []
        self.n = 0

    def _add(self, kind, content, **more):
        self.n += 1
        stamp = f"2026-12-30T00:{self.n // 60:02d}:{self.n % 60:02d}.000Z"
        self.rows.append({"type": kind, "timestamp": stamp, "message": {"role": kind, "id": f"msg_{self.n}", "content": content}, **more})

    def user(self, text):
        self._add("user", text)
        return self

    def say(self, text):
        self._add("assistant", [{"type": "text", "text": text}])
        return self

    def tool(self, name, given, result, error=False, extra=None):
        i = f"toolu_{self.n}"
        self._add("assistant", [{"type": "tool_use", "id": i, "name": name, "input": given}])
        block = {"type": "tool_result", "tool_use_id": i, "content": result} | ({"is_error": True} if error else {})
        self._add("user", [block], **({"toolUseResult": extra} if extra is not None else {}))
        return self

    def read(self, path, text, start=1, total=None):
        lines = text.split("\n")
        body = "\n".join(f"{i}\t{s}" for i, s in enumerate(lines, start))
        info = {"filePath": path, "content": text, "numLines": len(lines), "startLine": start, "totalLines": total or start + len(lines) - 1}
        return self.tool("Read", {"file_path": path}, body, extra={"type": "text", "file": info})

    def fetch(self, url, answer, left=0):
        note = f"[WebFetch note: this answer is from {url}]\n\n{answer}"
        if left:
            note += f"\n\n[WebFetch note: this page's text is {100000 + left} characters long and the answer above covers only characters 0 to 100000; the final {left} were not read - to read on, call WebFetch again with the same url and offset: 100000.]"
        return self.tool(
            "WebFetch",
            {"url": url, "prompt": "Summarize"},
            note,
            extra={"bytes": 1, "code": 200, "codeText": "OK", "durationMs": 1, "result": answer, "url": url},
        )

    def search(self, query, links, prose):
        rows = json.dumps([{"title": t, "url": u} for t, u in links])
        return self.tool("WebSearch", {"query": query}, f'Web search results for query: "{query}"\n\nLinks: {rows}\n\n{prose}')

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows), encoding="utf-8")
        return path
