from __future__ import annotations

import sqlite3
import secrets
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterable

from config import DB_PATH, ensure_app_dirs


@contextmanager
def connect():
    ensure_app_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                sensitivity TEXT NOT NULL,
                storage_type TEXT NOT NULL,
                original_filename TEXT,
                encrypted_path TEXT,
                external_url TEXT,
                checksum TEXT,
                notes TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS shares (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient TEXT NOT NULL,
                purpose TEXT NOT NULL,
                expires_on TEXT NOT NULL,
                access_mode TEXT NOT NULL,
                watermark TEXT,
                pdf_path TEXT,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS share_documents (
                share_id INTEGER NOT NULL,
                document_id INTEGER NOT NULL,
                PRIMARY KEY (share_id, document_id),
                FOREIGN KEY (share_id) REFERENCES shares(id),
                FOREIGN KEY (document_id) REFERENCES documents(id)
            );

            CREATE TABLE IF NOT EXISTS access_tokens (
                token TEXT PRIMARY KEY,
                share_id INTEGER NOT NULL,
                document_id INTEGER NOT NULL,
                expires_on TEXT NOT NULL,
                max_accesses INTEGER NOT NULL,
                access_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL,
                last_accessed_at TEXT,
                FOREIGN KEY (share_id) REFERENCES shares(id),
                FOREIGN KEY (document_id) REFERENCES documents(id)
            );
            """
        )


def add_document(
    *,
    name: str,
    category: str,
    sensitivity: str,
    storage_type: str,
    original_filename: str | None = None,
    encrypted_path: str | None = None,
    external_url: str | None = None,
    checksum: str | None = None,
    notes: str | None = None,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO documents (
                name, category, sensitivity, storage_type, original_filename,
                encrypted_path, external_url, checksum, notes, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                category,
                sensitivity,
                storage_type,
                original_filename,
                encrypted_path,
                external_url,
                checksum,
                notes,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return int(cur.lastrowid)


def list_documents(active_only: bool = True) -> list[sqlite3.Row]:
    query = "SELECT * FROM documents"
    params: tuple[int, ...] = ()
    if active_only:
        query += " WHERE is_active = ?"
        params = (1,)
    query += " ORDER BY category, name"
    with connect() as conn:
        return list(conn.execute(query, params).fetchall())


def get_documents_by_ids(document_ids: Iterable[int]) -> list[sqlite3.Row]:
    ids = list(document_ids)
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    with connect() as conn:
        return list(
            conn.execute(
                f"SELECT * FROM documents WHERE id IN ({placeholders}) ORDER BY category, name",
                ids,
            ).fetchall()
        )


def create_share(
    *,
    recipient: str,
    purpose: str,
    expires_on: str,
    access_mode: str,
    watermark: str,
    document_ids: list[int],
) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO shares (
                recipient, purpose, expires_on, access_mode, watermark, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                recipient,
                purpose,
                expires_on,
                access_mode,
                watermark,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        share_id = int(cur.lastrowid)
        conn.executemany(
            "INSERT INTO share_documents (share_id, document_id) VALUES (?, ?)",
            [(share_id, doc_id) for doc_id in document_ids],
        )
        return share_id


def update_share_pdf_path(share_id: int, pdf_path: Path) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE shares SET pdf_path = ? WHERE id = ?",
            (str(pdf_path), share_id),
        )


def revoke_share(share_id: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE shares SET status = 'REVOKED' WHERE id = ?", (share_id,))
        conn.execute(
            "UPDATE access_tokens SET status = 'REVOKED' WHERE share_id = ?",
            (share_id,),
        )


def list_shares() -> list[sqlite3.Row]:
    with connect() as conn:
        return list(
            conn.execute(
                """
                SELECT
                    shares.*,
                    COUNT(share_documents.document_id) AS document_count
                FROM shares
                LEFT JOIN share_documents ON shares.id = share_documents.share_id
                GROUP BY shares.id
                ORDER BY shares.created_at DESC
                """
            ).fetchall()
        )


def create_access_tokens(
    *,
    share_id: int,
    document_ids: list[int],
    expires_on: str,
    max_accesses: int,
) -> dict[int, str]:
    token_by_document_id: dict[int, str] = {}
    with connect() as conn:
        for document_id in document_ids:
            token = secrets.token_urlsafe(32)
            token_by_document_id[document_id] = token
            conn.execute(
                """
                INSERT INTO access_tokens (
                    token, share_id, document_id, expires_on, max_accesses, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    token,
                    share_id,
                    document_id,
                    expires_on,
                    max(1, int(max_accesses)),
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
    return token_by_document_id


def get_access_token_details(token: str) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(
            """
            SELECT
                access_tokens.*,
                shares.recipient,
                shares.purpose,
                shares.status AS share_status,
                documents.name,
                documents.category,
                documents.sensitivity,
                documents.storage_type,
                documents.original_filename,
                documents.encrypted_path,
                documents.external_url
            FROM access_tokens
            JOIN shares ON shares.id = access_tokens.share_id
            JOIN documents ON documents.id = access_tokens.document_id
            WHERE access_tokens.token = ?
            """,
            (token,),
        ).fetchone()


def record_token_access(token: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE access_tokens
            SET access_count = access_count + 1,
                last_accessed_at = ?
            WHERE token = ?
            """,
            (datetime.now().isoformat(timespec="seconds"), token),
        )


def revoke_token(token: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE access_tokens SET status = 'REVOKED' WHERE token = ?",
            (token,),
        )


def list_tokens_for_share(share_id: int) -> list[sqlite3.Row]:
    with connect() as conn:
        return list(
            conn.execute(
                """
                SELECT
                    access_tokens.*,
                    documents.name
                FROM access_tokens
                JOIN documents ON documents.id = access_tokens.document_id
                WHERE access_tokens.share_id = ?
                ORDER BY documents.name
                """,
                (share_id,),
            ).fetchall()
        )
