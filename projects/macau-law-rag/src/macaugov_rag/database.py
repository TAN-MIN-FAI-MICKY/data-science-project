from __future__ import annotations

from .models import Document


class PostgresDocumentStore:
    """PostgreSQL JSONB store for document metadata and source text."""

    def __init__(self, database_url: str, initialize_schema: bool = True) -> None:
        try:
            import psycopg
            from psycopg.types.json import Jsonb
        except ImportError as exc:
            raise RuntimeError("PostgreSQL storage requires `pip install -e '.[postgres]'`") from exc
        self._psycopg = psycopg
        self._jsonb = Jsonb
        self._database_url = database_url
        if initialize_schema:
            with self._psycopg.connect(database_url) as connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS official_documents ("
                    "document_id TEXT PRIMARY KEY, language TEXT NOT NULL, document_type TEXT NOT NULL, "
                    "source_url TEXT NOT NULL, content_hash TEXT, status TEXT NOT NULL, "
                    "payload JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
                )

    def upsert(self, documents: list[Document]) -> None:
        if not documents:
            return
        rows = [
            (
                document.document_id,
                document.language,
                document.document_type,
                document.source_url,
                document.content_hash,
                document.status,
                self._jsonb(document.model_dump(mode="json")),
            )
            for document in documents
        ]
        with self._psycopg.connect(self._database_url) as connection:
            connection.executemany(
                "INSERT INTO official_documents "
                "(document_id, language, document_type, source_url, content_hash, status, payload) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (document_id) DO UPDATE SET language=EXCLUDED.language, "
                "document_type=EXCLUDED.document_type, source_url=EXCLUDED.source_url, "
                "content_hash=EXCLUDED.content_hash, status=EXCLUDED.status, payload=EXCLUDED.payload, "
                "updated_at=now()",
                rows,
            )

    def load_all(self) -> list[Document]:
        with self._psycopg.connect(self._database_url) as connection:
            rows = connection.execute("SELECT payload FROM official_documents ORDER BY document_id").fetchall()
        return [Document.model_validate(row[0]) for row in rows]

    def lookup(self, document_id: str) -> Document | None:
        with self._psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                "SELECT payload FROM official_documents WHERE document_id=%s", (document_id,)
            ).fetchone()
        return Document.model_validate(row[0]) if row else None

    def check(self) -> None:
        with self._psycopg.connect(self._database_url) as connection:
            connection.execute("SELECT 1").fetchone()
