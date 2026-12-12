"""Try to hold the last ticket for one request. No payment is involved."""
from contextlib import closing
import sqlite3
import sys


def reserve(database, order):
    with closing(sqlite3.connect(database)) as db:
        seen, = db.execute("SELECT available FROM inventory WHERE show_id = 1").fetchone()
        with db:
            db.execute("INSERT INTO requests VALUES (?, ?, 'ready')", (order, seen))
        # Give both workers the same starting point before either writes a hold.
        if sys.stdin.buffer.readline() != b"reserve\n":
            raise RuntimeError("The checker did not release this request")
        with db:
            held = seen > 0 and db.execute(
                "UPDATE inventory SET available = available - 1 WHERE show_id = 1 AND available > 0"
            ).rowcount == 1
            if held:
                db.execute("INSERT INTO holds VALUES (?, 1, 1)", (order,))
            db.execute("UPDATE requests SET result = ? WHERE order_id = ?",
                       ("held" if held else "sold_out", order))


if __name__ == "__main__":
    reserve(*sys.argv[1:])
