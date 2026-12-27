"""Private, local batch ledger. Never use a shared database across tenants."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .finops import Batch, money, summarize, units


def ingest(path, batch_id, batch):
    if not batch_id.strip() or len(batch_id) > 160:
        raise ValueError("invalid batch ID")
    rows = [dict(row.model_dump(), amount=money(units(row.amount))) for row in batch.rows]
    payload = json.dumps(sorted(rows, key=lambda x: tuple(x.values())), sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS batches "
                   "(id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)")
        previous = db.execute("SELECT digest FROM batches WHERE id=?", (batch_id,)).fetchone()
        if previous and previous[0] != digest:
            raise ValueError("batch ID already used with different content")
        if not previous:
            if db.execute("SELECT 1 FROM batches WHERE digest=?", (digest,)).fetchone():
                raise ValueError("duplicate content under a different ID")
            db.execute("INSERT INTO batches VALUES (?,?,?)", (batch_id, digest, payload))
        batches = db.execute("SELECT payload FROM batches")
        report = summarize(row for (data,) in batches for row in
                           Batch(version="awsfc.cost.v1", rows=json.loads(data)).rows)
        return {"inserted": not previous, "digest": digest, "report": report.model_dump()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("batch_id")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    print(json.dumps(ingest(args.database, args.batch_id, Batch.model_validate_json(args.file.read_bytes()))))
