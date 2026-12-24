"""Test the onboarding reader's permissions without retrieving any rows."""
import os
import sys
from contextlib import closing


def main():
    try:
        try:
            import psycopg as pg
        except ImportError:
            import psycopg2 as pg
        dsn = os.environ["SUPABASE_READONLY_URL"]
        with closing(pg.connect(dsn, connect_timeout=10, sslmode="require")) as db:
            if hasattr(db, "set_session"):
                db.set_session(readonly=True)
            else:
                db.read_only = True
            with db.cursor() as cur:
                cur.execute("SHOW transaction_read_only")
                if cur.fetchone()[0] != "on":
                    return 1
                cur.execute("SELECT o.id, c.slug FROM groundwork.onboardings o "
                            "LEFT JOIN groundwork.clients c ON c.id=o.client_id LIMIT 0")
        print("Supabase: read-only onboarding query OK")
        return 0
    except Exception as exc:
        print("Supabase check failed:", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
