"""Local retry example. Persist actual orders and notification attempts before returning."""
import json
from pathlib import Path
import sqlite3


policy = json.loads(Path(__file__).with_name("policy.json").read_bytes())
db = sqlite3.connect("orders.sqlite3")
with db:
    db.execute("create table orders (order_id text, attempt integer)")
    db.execute("create table notifications (order_id text, attempt integer)")
for attempt in (1, 2):
    # The second request retries the same order after a lost reply.
    with db:
        if attempt == 1 or not policy["deduplicate_order"]:
            db.execute("insert into orders values (?,?)", ("A-410", attempt))
        if attempt == 1 or not policy["deduplicate_message"]:
            db.execute("insert into notifications values (?,?)", ("A-410", attempt))
db.close()
