"""Lightweight migration runner for Trendcord (SQLite).

Usage:
    python migrate.py            # apply all pending migrations
    python migrate.py --status   # show applied/pending
"""
import os
import sys
import sqlite3
import glob
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS_DIR = os.path.join(ROOT, "migrations")
DEFAULT_DB = os.path.join(ROOT, "data", "trendyol_tracker.sqlite")


def get_db_path():
    return os.getenv("DATABASE_PATH", DEFAULT_DB)


def ensure_dir():
    os.makedirs(os.path.dirname(get_db_path()), exist_ok=True)
    os.makedirs(MIGRATIONS_DIR, exist_ok=True)


def connect():
    conn = sqlite3.connect(get_db_path(), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def ensure_migrations_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version TEXT PRIMARY KEY,
        applied_at TIMESTAMP NOT NULL
    )""")
    conn.commit()


def applied_versions(conn):
    cur = conn.execute("SELECT version FROM schema_migrations")
    return {r[0] for r in cur.fetchall()}


def run(status_only=False):
    ensure_dir()
    conn = connect()
    ensure_migrations_table(conn)
    done = applied_versions(conn)

    files = sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql")))
    pending = [f for f in files if os.path.basename(f) not in done]

    if status_only:
        print(f"Applied: {len(done)}")
        for f in files:
            mark = "OK" if os.path.basename(f) in done else "PENDING"
            print(f"  [{mark}] {os.path.basename(f)}")
        conn.close()
        return

    for f in pending:
        name = os.path.basename(f)
        print(f"Applying {name} ...")
        with open(f, "r", encoding="utf-8") as fh:
            sql = fh.read()
        try:
            conn.executescript(sql)
            conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                         (name, datetime.now(timezone.utc).isoformat()))
            conn.commit()
            print(f"  done")
        except Exception as e:
            conn.rollback()
            print(f"  FAILED: {e}")
            conn.close()
            sys.exit(1)
    conn.close()
    print("Migrations complete.")


if __name__ == "__main__":
    if "--status" in sys.argv:
        run(status_only=True)
    else:
        run()