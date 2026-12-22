import hashlib
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).resolve().parents[2] / "db" / "migrations"


def connect():
    return psycopg.connect(
        host="127.0.0.1", port=5432, dbname="fcpt",
        user=os.getenv("FCPT_USER", "postgres"),
        password=os.getenv("FCPT_PASSWORD"), connect_timeout=4,
        row_factory=dict_row,
    )


def migrate():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(726301)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS public.fcpt_migrations (
                filename text PRIMARY KEY, checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        for path in sorted(MIGRATIONS.glob("*.sql")):
            sql = path.read_text(encoding="utf-8")
            digest = hashlib.sha256(sql.encode()).hexdigest()
            row = db.execute(
                "SELECT checksum FROM public.fcpt_migrations WHERE filename = %s",
                (path.name,),
            ).fetchone()
            if row:
                if row["checksum"] != digest:
                    raise RuntimeError(f"Applied migration changed: {path.name}")
                continue
            db.execute(sql)
            db.execute("INSERT INTO public.fcpt_migrations VALUES (%s, %s)",
                       (path.name, digest))
            print("Applied", path.name, flush=True)
