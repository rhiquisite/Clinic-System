import os
from contextlib import contextmanager
import psycopg2


@contextmanager
def cursor():
    """Commit on success, roll back on error."""
    conn = psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=10)
    try:
        yield conn.cursor()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()