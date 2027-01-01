"""The text of a PDF, read in a separate process that can be stopped.

A PDF from the web is untrusted: a broken or hostile one can keep a parser busy or use up memory. `extract` runs
this file as its own program (PDF in on stdin, text out on stdout) and ends it after TIMEOUT seconds, so the worst
a bad file can do is not be read.
"""

from __future__ import annotations

import os
import subprocess
import sys

TIMEOUT = 40.0
MAX_PAGES = 60
MAX_CHARS = 600_000


def extract(data: bytes) -> str:
    """The text, or "" if it can't be read (scanned, encrypted, damaged or too slow)."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # type: ignore[attr-defined]
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "HOME")}  # no tokens
    try:
        p = subprocess.run([sys.executable, "-I", "-m", "scholar.sources.pdftext"], input=data, capture_output=True,
                           timeout=TIMEOUT, creationflags=flags, env=env)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return p.stdout.decode("utf-8", errors="replace") if p.returncode == 0 else ""


def main() -> int:
    import io
    import logging

    from pypdf import PdfReader

    logging.disable(logging.CRITICAL)
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    size, out = 0, []
    for i, page in enumerate(reader.pages):
        if i >= MAX_PAGES or size > MAX_CHARS:
            break
        out.append(page.extract_text() or "")
        size += len(out[-1])
    sys.stdout.buffer.write("\n".join(out)[:MAX_CHARS].encode("utf-8", errors="replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
