"""Drop GPU-only packages from a uv requirements file."""

from __future__ import annotations

import sys
from pathlib import Path


def _keep(source: str) -> str:
    kept: list[str] = []
    skip = False
    for line in source.splitlines(keepends=True):
        stripped = line.strip()
        is_header = bool(stripped) and not stripped.startswith("#") and not stripped.startswith("--")
        is_header = is_header and not line[:1].isspace()
        if is_header:
            name = stripped.split("==", 1)[0].split("[", 1)[0].split(";", 1)[0].strip().lower()
            skip = name in {"torch", "triton"} or name.startswith(("nvidia-", "cuda-"))
        if not skip:
            kept.append(line)
    return "".join(kept)


def main() -> int:
    source = Path(sys.argv[1])
    target = Path(sys.argv[2])
    target.write_text(_keep(source.read_text(encoding="utf-8")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
