"""Connessione a Postgres e migrazioni.

Le migrazioni sono i file lab/migrazioni/NNN_*.sql, applicati in ordine una volta sola. Un
lock di sessione evita che due istanze le applichino insieme.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg

MIGRAZIONI = Path(__file__).resolve().parent / "migrazioni"
LOCK_MIGRAZIONI = 7_361_001


def url() -> str:
    u = os.environ.get("DATABASE_URL")
    if not u:
        raise RuntimeError("manca DATABASE_URL")
    return u


def connetti(dsn: str | None = None) -> psycopg.Connection:
    """Autocommit: ogni scrittura sta in un `with conn.transaction()` esplicito."""
    return psycopg.connect(dsn or url(), autocommit=True)


def migra(conn: psycopg.Connection) -> list[str]:
    """Applica le migrazioni mancanti; restituisce tutte quelle applicate, in ordine."""
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_MIGRAZIONI,))
    try:
        with conn.transaction():
            conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrazioni (
                                versione  text PRIMARY KEY,
                                applicata timestamptz NOT NULL DEFAULT now())""")
        fatte = {r[0] for r in conn.execute("SELECT versione FROM schema_migrazioni")}
        for f in sorted(MIGRAZIONI.glob("*.sql")):
            if f.stem in fatte:
                continue
            with conn.transaction():
                conn.execute(f.read_text())
                conn.execute("INSERT INTO schema_migrazioni (versione) VALUES (%s)", (f.stem,))
        return [r[0] for r in conn.execute("SELECT versione FROM schema_migrazioni ORDER BY versione")]
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_MIGRAZIONI,))
