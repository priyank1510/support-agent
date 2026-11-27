"""Qdrant backend over the REST API (no extra SDK dependency).

Enable with:
    VECTOR_BACKEND=qdrant
    QDRANT_URL=https://<cluster>.qdrant.io
    QDRANT_API_KEY=...
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from ...errors import RetrievalFailed
from .base import ScoredRecord, VectorRecord, VectorStore


def _point_id(raw: str) -> str:
    """Qdrant point ids must be UUIDs or unsigned ints; chunk ids are strings."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, raw))


class QdrantVectorStore(VectorStore):
    name = "qdrant"

    def __init__(self, url: str, api_key: str, collection: str) -> None:
        if not url:
            raise RetrievalFailed("QDRANT_URL is required when VECTOR_BACKEND=qdrant")
        self.collection = collection
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["api-key"] = api_key
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/"), headers=headers, timeout=20.0
        )
        self._ready = False

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        try:
            resp = await self._client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise RetrievalFailed(f"qdrant transport error: {exc}") from exc
        if resp.status_code >= 400:
            raise RetrievalFailed(f"qdrant {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    async def ensure_ready(self, dim: int) -> None:
        if self._ready:
            return
        try:
            resp = await self._client.get(f"/collections/{self.collection}")
            exists = resp.status_code == 200
        except httpx.HTTPError as exc:
            raise RetrievalFailed(f"qdrant unreachable: {exc}") from exc
        if not exists:
            await self._request(
                "PUT",
                f"/collections/{self.collection}",
                json={"vectors": {"size": dim, "distance": "Cosine"}},
            )
        self._ready = True

    async def upsert(self, records: list[VectorRecord]) -> None:
        if not records:
            return
        points = [
            {
                "id": _point_id(r.id),
                "vector": r.vector,
                "payload": {**r.payload, "chunk_id": r.id},
            }
            for r in records
        ]
        await self._request(
            "PUT",
            f"/collections/{self.collection}/points",
            params={"wait": "true"},
            json={"points": points},
        )

    async def search(
        self,
        vector: list[float],
        *,
        top_k: int,
        tier: str | None = None,
    ) -> list[ScoredRecord]:
        body: dict[str, Any] = {
            "vector": vector,
            "limit": top_k,
            "with_payload": True,
        }
        if tier:
            body["filter"] = {
                "should": [
                    {"key": "tier_scope", "match": {"any": [tier.lower(), "all"]}},
                ]
            }
        body_out = await self._request(
            "POST", f"/collections/{self.collection}/points/search", json=body
        )
        return [
            ScoredRecord(
                id=str(item.get("payload", {}).get("chunk_id") or item["id"]),
                score=float(item["score"]),
                payload=item.get("payload") or {},
            )
            for item in body_out.get("result", [])
        ]

    async def count(self) -> int:
        body = await self._request(
            "POST", f"/collections/{self.collection}/points/count", json={"exact": True}
        )
        return int(body.get("result", {}).get("count", 0))

    async def current_dim(self) -> int | None:
        try:
            body = await self._request("GET", f"/collections/{self.collection}")
        except RetrievalFailed:
            return None
        vectors = (
            body.get("result", {}).get("config", {}).get("params", {}).get("vectors")
        )
        if isinstance(vectors, dict):
            size = vectors.get("size")
            return int(size) if isinstance(size, int) else None
        return None

    async def clear(self) -> None:
        await self._request(
            "POST",
            f"/collections/{self.collection}/points/delete",
            params={"wait": "true"},
            json={"filter": {}},
        )
