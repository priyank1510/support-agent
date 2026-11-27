"""Pre-build the vector index so a read-only deployment can ship with it.

Serverless filesystems are read-only outside /tmp, and rebuilding on every cold
start would re-embed the whole corpus. Running this locally bakes the index
into the deployment artefact instead.

    python scripts/build_index.py

Writes to `data/kb-index.json` (override with VECTOR_INDEX_PATH).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import get_settings  # noqa: E402
from app.runtime import build_runtime  # noqa: E402

DEFAULT_OUTPUT = "data/kb-index.json"


async def main() -> int:
    settings = get_settings()
    if settings.vector_index_path in ("", "./.index/kb.json"):
        object.__setattr__(settings, "vector_index_path", DEFAULT_OUTPUT)

    runtime = build_runtime(settings)
    await runtime.llm.startup()
    try:
        report = await runtime.ensure_index(force=True)
    finally:
        await runtime.llm.shutdown()

    if report is None:
        print("no index was produced", file=sys.stderr)
        return 1

    target = SERVICE_ROOT / settings.vector_index_path
    size_mb = target.stat().st_size / 1_048_576 if target.exists() else 0.0
    print(
        f"indexed {report.chunks} chunks from {report.documents} documents\n"
        f"  provider : {report.provider} ({report.dim}-d)\n"
        f"  backend  : {report.backend}\n"
        f"  output   : {target} ({size_mb:.2f} MB)\n"
        f"  duration : {report.duration_ms}ms"
    )
    print(
        "\nSet VECTOR_INDEX_PATH="
        f"{settings.vector_index_path} in the deployment environment.\n"
        "Rebuild whenever the corpus or the embedding model changes — the "
        "service detects a dimension mismatch and would try to reindex at boot."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
