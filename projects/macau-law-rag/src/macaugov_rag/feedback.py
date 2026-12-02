from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any


class FeedbackStore:
    """Append-only local feedback store; replace with PostgreSQL in deployment."""

    def __init__(self, path: str | Path = "data/feedback/feedback.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()

    def append(self, record: dict[str, Any]) -> None:
        payload = {"created_at": datetime.now(UTC).isoformat(), **record}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(line) for line in lines if line.strip()]


class PostgresFeedbackStore:
    """PostgreSQL-backed feedback store, used when DATABASE_URL is configured."""

    def __init__(self, database_url: str) -> None:
        try:
            import psycopg
            from psycopg.types.json import Jsonb
        except ImportError as exc:
            raise RuntimeError("PostgreSQL feedback requires `pip install -e '.[postgres]'`") from exc
        self._psycopg = psycopg
        self._jsonb = Jsonb
        self._database_url = database_url
        with self._psycopg.connect(self._database_url) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS query_feedback ("
                "id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
                "payload JSONB NOT NULL)"
            )

    def append(self, record: dict[str, Any]) -> None:
        payload = {"created_at": datetime.now(UTC).isoformat(), **record}
        with self._psycopg.connect(self._database_url) as connection:
            connection.execute("INSERT INTO query_feedback (payload) VALUES (%s)", (self._jsonb(payload),))

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._psycopg.connect(self._database_url) as connection:
            rows = connection.execute(
                "SELECT payload FROM query_feedback ORDER BY id DESC LIMIT %s", (limit,)
            ).fetchall()
        return [row[0] for row in rows]


def feedback_store_from_env():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return PostgresFeedbackStore(database_url)
    return FeedbackStore(os.getenv("MACAUGOV_RAG_FEEDBACK_PATH", "data/feedback/feedback.jsonl"))
