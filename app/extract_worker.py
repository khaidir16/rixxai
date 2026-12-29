"""Child process that reads one uploaded file.

The parent passes the file on stdin and the file extension as the only
argument. The result goes to stdout as one JSON object. Parsing runs here, away
from the server process, under limits on CPU time and memory and without the
API key in the environment.
"""

from __future__ import annotations

import json
import sys

from app.documents import DocumentError, extract_text

CPU_SECONDS = 20
# Heap that the child may allocate. A free cloud instance has about 512 MB in total.
HEAP_BYTES = 256 * 1024 * 1024
ADDRESS_SPACE_BYTES = 1024 * 1024 * 1024
MAX_TEXT_CHARS = 600_000


def _limit_resources() -> None:
    try:
        import resource
    except ImportError:
        # Windows has no resource module. The timeout in the parent still applies.
        return
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS + 5))
    resource.setrlimit(resource.RLIMIT_DATA, (HEAP_BYTES, HEAP_BYTES))
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def main() -> int:
    _limit_resources()
    extension = sys.argv[1] if len(sys.argv) > 1 else ""
    payload = sys.stdin.buffer.read()
    try:
        text = extract_text(f"berkas{extension}", payload)
        result = {"ok": True, "text": text[:MAX_TEXT_CHARS], "cut": len(text) > MAX_TEXT_CHARS}
    except DocumentError as error:
        result = {"ok": False, "error": str(error)}
    except (MemoryError, RecursionError):
        result = {"ok": False, "error": "Berkas terlalu rumit untuk dibaca."}
    sys.stdout.write(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
