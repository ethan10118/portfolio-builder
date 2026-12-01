"""Small SQLite workspace store. Browser workspaces never share portfolios."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


class StoreError(ValueError):
    pass


class PortfolioStore:
    def __init__(self, path, *, max_total=5000):
        if type(max_total) is not int or max_total < 1:
            raise ValueError("max_total must be a positive integer.")
        self.max_total = max_total
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS portfolios (
                    id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    name TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS portfolio_owner ON portfolios(owner)")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def record(row):
        return {"id": row["id"], "name": row["name"],
                "config": json.loads(row["config_json"]), "updated_at": row["updated_at"]}

    def list(self, owner):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM portfolios WHERE owner = ? ORDER BY updated_at, id", (owner,)).fetchall()
        return [self.record(row) for row in rows]

    def save(self, owner, name, config, portfolio_id=None):
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            raise StoreError("Give the portfolio a name of 1 to 60 characters.")
        if portfolio_id is not None and (not isinstance(portfolio_id, str) or len(portfolio_id) > 64):
            raise StoreError("Invalid portfolio identifier.")
        if not isinstance(config, dict):
            raise StoreError("Send a portfolio configuration object.")
        name = name.strip()
        config = {**config, "name": name}
        timestamp = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(config, allow_nan=False)
        if len(payload.encode("utf-8")) > 64 * 1024:
            raise StoreError("This portfolio is too large to save.")
        with self.connect() as db:
            # A transaction serializes the count check and insertion.
            db.execute("BEGIN IMMEDIATE")
            if portfolio_id:
                existing = db.execute("SELECT id FROM portfolios WHERE id = ? AND owner = ?",
                                      (portfolio_id, owner)).fetchone()
                if existing is None:
                    raise StoreError("This portfolio does not exist in your browser workspace.")
                db.execute("UPDATE portfolios SET name=?, config_json=?, updated_at=? WHERE id=? AND owner=?",
                           (name, payload, timestamp, portfolio_id, owner))
            else:
                count = db.execute("SELECT COUNT(*) FROM portfolios WHERE owner=?", (owner,)).fetchone()[0]
                if count >= 20:
                    raise StoreError("A workspace can save at most 20 portfolios. Close one before saving another.")
                total = db.execute("SELECT COUNT(*) FROM portfolios").fetchone()[0]
                if total >= self.max_total:
                    raise StoreError("Saved portfolio storage is full. Existing portfolios can still be edited or deleted; export your result to keep a copy.")
                portfolio_id = str(uuid4())
                db.execute("INSERT INTO portfolios VALUES (?, ?, ?, ?, ?)",
                           (portfolio_id, owner, name, payload, timestamp))
        return {"id": portfolio_id, "name": name, "config": config, "updated_at": timestamp}

    def delete(self, owner, portfolio_id):
        with self.connect() as db:
            cursor = db.execute("DELETE FROM portfolios WHERE id=? AND owner=?", (portfolio_id, owner))
        return cursor.rowcount > 0
