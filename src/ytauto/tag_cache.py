from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone


SCHEMA = """
CREATE TABLE IF NOT EXISTS tag_cache (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  model TEXT NOT NULL,
  tags_json TEXT NOT NULL,
  created_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tag_cache_title_model ON tag_cache(title, model);
"""


@dataclass(frozen=True)
class CachedTags:
    title: str
    model: str
    tags: list[str]
    created_at_utc: str


class TagCache:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

    def get(self, title: str, model: str) -> CachedTags | None:
        cur = self.conn.execute(
            "SELECT title, model, tags_json, created_at_utc FROM tag_cache WHERE title=? AND model=? ORDER BY id DESC LIMIT 1",
            (title, model),
        )
        row = cur.fetchone()
        if not row:
            return None
        tags = json.loads(row[2])
        if not isinstance(tags, list):
            return None
        return CachedTags(title=row[0], model=row[1], tags=[str(t) for t in tags], created_at_utc=row[3])

    def put(self, title: str, model: str, tags: list[str]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            "INSERT INTO tag_cache(title, model, tags_json, created_at_utc) VALUES(?,?,?,?)",
            (title, model, json.dumps(tags, ensure_ascii=False), now),
        )
        self.conn.commit()

