from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.runtime import build_runtime  # noqa: E402


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # Never inherit a developer's real .env into the suite.
    return Settings(
        _env_file=None,
        openai_api_key="",
        vector_index_path=str(tmp_path / "kb.json"),
        enable_grounding_verifier=False,
        environment="local",
    )


@pytest.fixture
async def runtime(settings: Settings):
    rt = build_runtime(settings)
    await rt.llm.startup()
    await rt.ensure_index(force=True)
    try:
        yield rt
    finally:
        await rt.llm.shutdown()
