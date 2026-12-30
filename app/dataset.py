"""Letterboxd averages, themes and nanogenres, from a dataset on Hugging Face.

The first one is "Letterboxd 140M Movies Ratings 2026" by Titouan Mokrani (CC BY-NC 4.0).
Another one can be chosen on the private page. Its film table is turned into dataset.db once
per version, and dataset.db also remembers where it came from.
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
MOST = 600_000_000  # bytes
FIRST = {"name": "Letterboxd 140M Movies Ratings 2026", "author": "Titouan Mokrani", "license": "CC BY-NC 4.0"}
# What is needed, and how other authors may call it. The first name that is there is used.
COLUMNS = {
    "slug": ("film_slug", "slug", "movie_slug", "letterboxd_slug", "letterboxd_url", "film_url", "url", "link", "film_link"),
    "title": ("title", "film_title", "movie_title", "name", "film_name"),
    "year": ("year", "release_year", "film_year", "year_released"),
    "avg": ("letterboxd_rating", "average_rating", "avg_rating", "rating_average", "mean_rating", "rating"),
    "votes": ("letterboxd_rating_count", "rating_count", "ratings_count", "num_ratings", "vote_count", "votes"),
    "released": ("release_date", "released"),
    "minutes": ("runtime_minutes", "runtime", "minutes", "duration"),
    "tmdb": ("tmdb_id", "tmdb"),
    "genres": ("genres", "genre"),
    "countries": ("countries", "country"),
    "languages": ("languages", "language"),
    "themes": ("themes", "theme"),
    "mini_themes": ("mini_themes", "mini_theme"),
    "nanos": ("nanogenres", "nanogenre"),
    "directors": ("directors", "director"),
    "actors": ("actors", "cast"),
}
NEEDED = ("slug", "title", "year", "avg")
SCHEMA = """
CREATE TABLE film(slug TEXT PRIMARY KEY, key TEXT, title TEXT, year INTEGER, released TEXT, minutes INTEGER, tmdb INTEGER,
  avg REAL, votes INTEGER, genres TEXT, countries TEXT, languages TEXT, themes TEXT, nanos TEXT, directors TEXT) WITHOUT ROWID;
CREATE TABLE director(name TEXT, slug TEXT, film TEXT);
CREATE TABLE person(name TEXT PRIMARY KEY, slug TEXT) WITHOUT ROWID;
CREATE TABLE info(key TEXT PRIMARY KEY, value TEXT);
"""


def _ask(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"Sherboxd/{VERSION}"}), timeout=timeout)


def _read(settings, path):
    with _ask(f"{settings.dataset_host}/api/datasets/{path}") as answer:
        return json.loads(answer.read(20_000_000))


def _files(settings, repo):
    return {f["path"]: ((f.get("lfs") or {}).get("oid") or f.get("oid"), f.get("size") or 0)
            for f in _read(settings, f"{repo}/tree/main?recursive=true") if f.get("type", "file") == "file" and "path" in f}


def newest_version(settings, repo=None, file=FILE):
    """The fingerprint of the film table on Hugging Face right now."""
    try:
        return _files(settings, repo or settings.dataset_repo)[file]
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        raise Problem("The dataset page on Hugging Face could not be read. The old averages stay in use.")


def look_up(settings, repo):
    """What Hugging Face says about a dataset: who made it, its license and its parquet files, the likeliest one first."""
    try:
        about = _read(settings, repo)
        files = _files(settings, repo)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403, 404):
            raise Problem(f"There is no public dataset at huggingface.co/datasets/{repo}.")
        raise Problem("Hugging Face did not answer properly. Try again later.")
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        raise Problem("Hugging Face could not be read. Try again later.")
    if about.get("gated"):
        raise Problem("This dataset can only be downloaded after signing in, so Sherboxd cannot use it.")
    tables = [(f, *v) for f, v in files.items() if f.lower().endswith(".parquet") and v[1] <= MOST]
    if not tables:
        raise Problem("This dataset has no parquet file that Sherboxd can read.")
    tables.sort(key=lambda f: (not re.search(r"film|movie", f[0].rsplit("/", 1)[-1], re.I), f[2]))  # tables with single ratings are much bigger
    card = about.get("cardData") or {}
    license = card.get("license")
    license = license[0] if isinstance(license, list) and license else license
    source = {"repo": repo, "name": str(card.get("pretty_name") or repo.split("/")[1])[:120], "author": repo.split("/")[0], "license": _license(license)}
    if repo == settings.dataset_repo:
        source.update(FIRST)
    return source, tables[:3]


def _license(code):
    if not isinstance(code, str) or not code.strip():
        return "license not stated"
    found = re.fullmatch(r"cc-(by(?:-(?:nc|sa|nd))*)-([\d.]+)", code.lower())
    return f"CC {found.group(1).upper()} {found.group(2)}" if found else code[:40]


def download(settings, target, size=None, version=None, repo=None, file=FILE):
    url = f"{settings.dataset_host}/datasets/{repo or settings.dataset_repo}/resolve/main/{urllib.request.quote(file)}"
    part, check, total = target.with_suffix(".part"), hashlib.sha256(), 0
    try:
        with _ask(url, 120) as answer, open(part, "wb") as out:
            while (block := answer.read(1 << 20)) and total <= MOST:
                total += len(block)
                check.update(block)
                out.write(block)
    except OSError:
        part.unlink(missing_ok=True)
        raise Problem("The dataset could not be downloaded from Hugging Face. The old averages stay in use.")
    complete = total == size if size else True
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


# ---- reading values, whatever way they are written ---------------------------------------------
def _number(value, kind=int):
    try:
        number = float(value)
        return kind(number) if number == number and number > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _many(value):
    """A list, whether it comes as a list, as JSON or as text with commas."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.lstrip().startswith("[") else value.split(",")
        except ValueError:
            value = value.strip("[] ").replace("'", "").split(",")
    return value if isinstance(value, list) else []


def _words(value):
    found = (v.get("name") if isinstance(v, dict) else v for v in _many(value))
    return [v.strip() for v in found if isinstance(v, str) and v.strip()]


def _persons(value):
    for one in _many(value):
        name, slug = (one.get("name"), one.get("slug")) if isinstance(one, dict) else (one, None)
        if isinstance(name, str) and name.strip():
            yield name.strip(), slug if isinstance(slug, str) and slug and not slug.startswith("contributor:") else None


def _slug(value):
    text = str(value or "").strip()
    found = re.search(r"/film/([^/?#]+)", text)
    return found.group(1) if found else text if re.fullmatch(r"[^\s/]+", text) else None


def columns(names):
    """Which column of this table holds what."""
    lower = {n.lower(): n for n in names}
    return {what: next(lower[n] for n in options if n in lower) for what, options in COLUMNS.items() if any(n in lower for n in options)}


def build(parquet, target, version=None, tell=None, source=None):
    """Turns the film table into a small database. Reads it in pieces, so it needs little memory."""
    arrow.ready(target.parent / "tools", tell)
    import pyarrow as pa
    import pyarrow.parquet as pq

    if not _is_parquet(parquet):
        raise Problem(f"{parquet} is not a complete parquet file.")
    new = Path(str(target) + ".new")
    new.unlink(missing_ok=True)
    db = sqlite3.connect(new)
    try:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
        table = pq.ParquetFile(parquet)
        have = columns(table.schema_arrow.names)
        missing = [COLUMNS[c][0] for c in NEEDED if c not in have]
        if missing:
            raise Problem("The film table has another layout than Sherboxd knows. Missing: " + ", ".join(missing) + ".")
        for batch in table.iter_batches(batch_size=4000, columns=[have[c] for c in have if c != "actors"]):
            films, directors = [], []
            for row in batch.to_pylist():
                r = {what: row.get(name) for what, name in have.items()}
                slug, year = _slug(r["slug"]), _number(r["year"])
                title = re.sub(r"\s*\(\d{4}\)$", "", str(r["title"] or ""))
                if not slug or not title:
                    continue
                people = list(_persons(r.get("directors")))
                average = _number(r["avg"], float)
                films.append((
                    slug, film_key(title, year), title, year, str(r["released"])[:10] if r.get("released") else None,
                    _number(r.get("minutes")), _number(r.get("tmdb")), round(average, 2) if average else None, _number(r.get("votes")),
                    _pack(_words(r.get("genres"))), _pack(_words(r.get("countries"))), _pack(_words(r.get("languages"))),
                    _pack([*_words(r.get("themes")), *_words(r.get("mini_themes"))]), _pack(_words(r.get("nanos"))), _pack([p[0] for p in people]),
                ))
                directors += [(name, person, slug) for name, person in people]
            db.executemany("INSERT OR REPLACE INTO film VALUES(" + ",".join("?" * 15) + ")", films)
            db.executemany("INSERT INTO director VALUES(?,?,?)", directors)
        db.executescript("""CREATE INDEX film_by_key ON film(key); CREATE INDEX film_by_tmdb ON film(tmdb);
            CREATE INDEX film_by_year ON film(year, votes); CREATE INDEX director_by_name ON director(name);""")
        count, highest = db.execute("SELECT count(*), max(avg) FROM film").fetchone()
        if count < 50000:
            raise Problem(f"The dataset has only {count:,} films, so it was not used.")
        if not highest or highest > 5:
            raise Problem("The ratings in this dataset do not go from half a star to five stars, so it was not used.")
        gone = [name for name, what in (("themes", "themes"), ("nanogenres", "nanos"), ("number of ratings", "votes")) if what not in have]
        facts = {**(source or {}), "version": version, "films": str(count), "without": ", ".join(gone)}
        db.executemany("INSERT OR REPLACE INTO info VALUES(?,?)", facts.items())
        db.commit()
        db.close()
        os.replace(new, target)
        return count
    except pa.ArrowException as error:
        raise Problem(f"The film table could not be read ({type(error).__name__}).")
    finally:
        db.close()
        new.unlink(missing_ok=True)


def _pack(values):
    return json.dumps(values, ensure_ascii=False, separators=(",", ":")) if values else None


def compare(old, new, films):
    """Is the new dataset about the same films, with about the same averages? Films are (name, year)."""
    before = after = both = 0
    apart = 0.0
    for name, year in films:
        a, b = (next((r["avg"] for r in d.by_key(film_key(name, year)) if r["avg"]), None) for d in (old, new))
        before += a is not None
        after += b is not None
        if a is not None and b is not None:
            both += 1
            apart += abs(a - b)
    if after < max(before, 1) * 0.9:
        raise Problem(f"The new dataset knows only {after:,} of your films, the one in use knows {before:,}. Nothing was changed.")
    if both and apart / both > 0.35:
        raise Problem(f"The averages in the new dataset are very different ({apart / both:.2f} stars per film), so they are probably not Letterboxd averages. Nothing was changed.")
    return after


def add_people(parquet, target, slugs):
    """Remembers how Letterboxd writes the names of people in the owner's films, for links."""
    arrow.ready(target.parent / "tools")
    import pyarrow.parquet as pq

    table, seen = pq.ParquetFile(parquet), {}
    have = columns(table.schema_arrow.names)
    roles = [c for c in ("directors", "actors") if c in have]
    for batch in table.iter_batches(batch_size=4000, columns=[have[c] for c in ("slug", *roles)]) if roles else ():
        rows = [i for i, s in enumerate(batch.column(have["slug"]).to_pylist()) if _slug(s) in slugs]
        for row in batch.take(rows).to_pylist():
            for role in roles:
                for name, slug in _persons(row[have[role]]):
                    if slug:
                        seen.setdefault(name, slug)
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

    def source(self, settings):
        """Where the averages in use come from, for the credit line and for updates."""
        if not self.info("repo"):
            return {**FIRST, "repo": settings.dataset_repo, "file": FILE}
        return {k: self.info(k) for k in ("repo", "file", "name", "author", "license")}

    def close(self):
        if self.db:
            self.db.close()
            self.db = None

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
