"""state.db: everything about the owner that cannot be downloaded again.

The export zip is the base. The feed is laid on top of it. Both use the same
entry numbers, so an entry is never counted twice.
"""

import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS info(key TEXT PRIMARY KEY, value TEXT);

-- from the export zip, replaced as a whole by every newer zip
CREATE TABLE IF NOT EXISTS zip_film(id INTEGER PRIMARY KEY, name TEXT, year INTEGER, added TEXT, rating REAL, liked INTEGER);
CREATE TABLE IF NOT EXISTS zip_entry(id INTEGER PRIMARY KEY, name TEXT, year INTEGER, watched TEXT, logged TEXT, rating REAL, rewatch INTEGER, review INTEGER);
CREATE TABLE IF NOT EXISTS zip_list(code TEXT PRIMARY KEY, name TEXT, about TEXT);

-- from the feed, one row per diary entry, always the newest version
CREATE TABLE IF NOT EXISTS feed_entry(id INTEGER PRIMARY KEY, name TEXT, year INTEGER, slug TEXT, kind TEXT, tmdb INTEGER,
  watched TEXT, logged TEXT, rating REAL, rewatch INTEGER, liked INTEGER, review INTEGER, first_seen TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS gone_entry(id INTEGER PRIMARY KEY, seen TEXT);
CREATE TABLE IF NOT EXISTS list_about(link TEXT PRIMARY KEY, about TEXT);

-- the owner's own corrections, they survive every new zip
CREATE TABLE IF NOT EXISTS fix(film TEXT PRIMARY KEY, kind TEXT, tmdb INTEGER, made TEXT);
CREATE TABLE IF NOT EXISTS accepted(film TEXT PRIMARY KEY, made TEXT);

-- the watchlist as it was at the last look, and what changed since then
CREATE TABLE IF NOT EXISTS watchlist(slug TEXT PRIMARY KEY, title TEXT, year INTEGER);
CREATE TABLE IF NOT EXISTS watchlist_change(day TEXT, slug TEXT, what TEXT, PRIMARY KEY(slug, what, day));
"""


class State:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM info WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO info VALUES(?,?)", (key, json.dumps(value)))

    def rows(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def backup(self, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        copy = sqlite3.connect(target)
        with copy:
            self.db.backup(copy)
        copy.close()
