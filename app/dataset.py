"""Letterboxd averages, themes and nanogenres.

They come from the dataset "Letterboxd 140M Movies Ratings 2026" by Titouan Mokrani
on Hugging Face (CC BY-NC 4.0). films.parquet is turned into dataset.db once per version.
"""

import hashlib
import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION, arrow
from .settings import Problem
from .text import film_key

FILE = "data/films.parquet"
COLUMNS = ["film_slug", "title", "year", "release_date", "runtime_minutes", "directors", "countries", "languages", "genres",
           "themes", "mini_themes", "nanogenres", "tmdb_id", "letterboxd_rating", "letterboxd_rating_count"]
SCHEMA = """
CREATE TABLE film(slug TEXT PRIMARY KEY, key TEXT, title TEXT, year INTEGER, released TEXT, minutes INTEGER, tmdb INTEGER,
  avg REAL, votes INTEGER, genres TEXT, countries TEXT, languages TEXT, themes TEXT, nanos TEXT, directors TEXT) WITHOUT ROWID;
CREATE TABLE director(name TEXT, slug TEXT, film TEXT);
CREATE TABLE person(name TEXT PRIMARY KEY, slug TEXT) WITHOUT ROWID;
CREATE TABLE info(key TEXT PRIMARY KEY, value TEXT);
"""


def _ask(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"Sherboxd/{VERSION}"}), timeout=timeout)


def newest_version(settings):
    """The fingerprint of films.parquet on Hugging Face right now."""
    url = f"{settings.dataset_host}/api/datasets/{settings.dataset_repo}/tree/main/data"
    try:
        with _ask(url) as answer:
            for entry in json.loads(answer.read()):
                if entry.get("path") == FILE:
                    return (entry.get("lfs") or {}).get("oid") or entry.get("oid"), entry.get("size")
    except (OSError, ValueError, AttributeError):
        pass
    raise Problem("The dataset page on Hugging Face could not be read. The old averages stay in use.")


def download(settings, target, size=None, version=None):
    url = f"{settings.dataset_host}/datasets/{settings.dataset_repo}/resolve/main/{FILE}"
    part, check = target.with_suffix(".part"), hashlib.sha256()
    try:
        with _ask(url, 120) as answer, open(part, "wb") as out:
            while block := answer.read(1 << 20):
                check.update(block)
                out.write(block)
    except OSError:
        part.unlink(missing_ok=True)
        raise Problem("The dataset could not be downloaded from Hugging Face. The old averages stay in use.")
    complete = part.stat().st_size == size if size else True
    if len(version or "") == 64:  # the version is the fingerprint of the file
        complete = check.hexdigest() == version
    if not complete or not _is_parquet(part):
        part.unlink(missing_ok=True)
        raise Problem("The dataset download was incomplete. The old averages stay in use.")
    os.replace(part, target)


def _is_parquet(path):
    try:
        with open(path, "rb") as f:
            head = f.read(4)
            f.seek(-4, 2)
            return head == b"PAR1" and f.read(4) == b"PAR1"
    except OSError:  # missing, or shorter than four bytes
        return False


def build(parquet, target, version=None, tell=None):
    """Turns films.parquet into a small database. Reads it in pieces, so it needs little memory."""
    arrow.ready(target.parent / "tools", tell)
    import pyarrow.parquet as pq

    if not _is_parquet(parquet):
        raise Problem(f"{parquet} is not a complete parquet file.")
    new = Path(str(target) + ".new")
    new.unlink(missing_ok=True)
    db = sqlite3.connect(new)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    pack = lambda values: json.dumps(values, ensure_ascii=False, separators=(",", ":")) if values else None
    source = pq.ParquetFile(parquet)
    missing = set(COLUMNS) - set(source.schema_arrow.names)
    if missing:
        raise Problem("The dataset has changed its layout. Missing: " + ", ".join(sorted(missing)))
    for batch in source.iter_batches(batch_size=4000, columns=COLUMNS):
        films, directors = [], []
        for r in batch.to_pylist():
            title = re.sub(r"\s*\(\d{4}\)$", "", r["title"] or "")
            people = [(d["name"], None if (d["slug"] or "").startswith("contributor:") else d["slug"]) for d in r["directors"] or [] if d["name"]]
            films.append((
                r["film_slug"], film_key(title, r["year"]), title, r["year"], str(r["release_date"]) if r["release_date"] else None,
                r["runtime_minutes"], r["tmdb_id"], round(r["letterboxd_rating"], 2) if r["letterboxd_rating"] else None,
                r["letterboxd_rating_count"], pack(r["genres"]), pack(r["countries"]), pack(r["languages"]),
                pack([*(r["themes"] or []), *(r["mini_themes"] or [])]), pack(r["nanogenres"]), pack([p[0] for p in people]),
            ))
            directors += [(name, slug, r["film_slug"]) for name, slug in people]
        db.executemany("INSERT OR REPLACE INTO film VALUES(" + ",".join("?" * 15) + ")", films)
        db.executemany("INSERT INTO director VALUES(?,?,?)", directors)
    db.executescript("""CREATE INDEX film_by_key ON film(key); CREATE INDEX film_by_tmdb ON film(tmdb);
        CREATE INDEX film_by_year ON film(year, votes); CREATE INDEX director_by_name ON director(name);""")
    count = db.execute("SELECT count(*) FROM film").fetchone()[0]
    if count < 50000:
        raise Problem(f"The dataset has only {count} films, so it was not used.")
    db.execute("INSERT INTO info VALUES('version',?)", (version,))
    db.commit()
    db.close()
    os.replace(new, target)
    return count


def add_people(parquet, target, slugs):
    """Remembers how Letterboxd writes the names of people in the owner's films, for links."""
    arrow.ready(target.parent / "tools")
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    source, wanted, seen = pq.ParquetFile(parquet), pa.array(sorted(slugs)), {}
    for batch in source.iter_batches(batch_size=8000, columns=["film_slug", "actors", "directors"]):
        part = batch.filter(pc.is_in(batch.column("film_slug"), value_set=wanted))
        for row in part.to_pylist():
            for person in [*(row["directors"] or []), *(row["actors"] or [])]:
                if person["slug"] and not person["slug"].startswith("contributor:"):
                    seen.setdefault(person["name"], person["slug"])
    db = sqlite3.connect(target)
    with db:
        db.execute("DELETE FROM person")
        db.executemany("INSERT OR IGNORE INTO person VALUES(?,?)", seen.items())
        db.execute("INSERT OR REPLACE INTO info VALUES('people_for',?)", (str(len(slugs)),))
    db.close()
    return len(seen)


class Dataset:
    """Read-only view of dataset.db. Works, with empty answers, when there is no dataset yet."""

    def __init__(self, path):
        self.path = path
        self.db = None
        if path.is_file():
            self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            self.db.row_factory = sqlite3.Row

    @property
    def ready(self):
        return self.db is not None

    def info(self, key):
        row = self.db.execute("SELECT value FROM info WHERE key=?", (key,)).fetchone() if self.db else None
        return row[0] if row else None

    def _all(self, sql, args=()):
        return self.db.execute(sql, args).fetchall() if self.db else []

    def by_key(self, key):
        return self._all("SELECT * FROM film WHERE key=? ORDER BY coalesce(votes,0) DESC", (key,))

    def by_slug(self, slug):
        rows = self._all("SELECT * FROM film WHERE slug=?", (slug,))
        return rows[0] if rows else None

    def by_tmdb(self, tmdb):
        rows = self._all("SELECT * FROM film WHERE tmdb=? ORDER BY coalesce(votes,0) DESC LIMIT 1", (tmdb,))
        return rows[0] if rows else None

    def of_year(self, year, votes):
        return self._all("SELECT * FROM film WHERE year=? AND votes>=? AND avg IS NOT NULL ORDER BY avg DESC, votes DESC", (year, votes))

    def of_director(self, name):
        return self._all("SELECT f.*, d.slug AS person FROM director d JOIN film f ON f.slug=d.film WHERE d.name=?", (name,))

    def people(self):
        return dict(self._all("SELECT name, slug FROM person"))
