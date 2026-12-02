"""Reset the database to a fresh queue: `uv run -m backend.seed`."""

from backend import db


def reset() -> int:
    """Empty every table and seed it again from data/, in one transaction."""
    db.init()
    conn = db.connect()
    with conn:
        conn.execute("DELETE FROM runs")
        conn.execute("DELETE FROM steps")
        conn.execute("DELETE FROM payments")
        conn.execute("DELETE FROM decisions")
        conn.execute("DELETE FROM claims")
        conn.execute("DELETE FROM policies")
        conn.execute("DELETE FROM customers")
        conn.execute("DELETE FROM handlers")
        conn.execute("DELETE FROM settings")
        db.seed(conn)
    waiting = conn.execute(
        "SELECT COUNT(*) FROM claims WHERE status = 'waiting'"
    ).fetchone()[0]
    conn.close()
    return waiting


def main() -> None:
    """Reset the database and say how many claims are waiting."""
    waiting = reset()
    print(f"Reset {db.path()}: {waiting} claims waiting.")


if __name__ == "__main__":
    main()
