"""Puts everything together: which films were seen, when, and what is known about each of them."""

import json
from dataclasses import dataclass, field

from .names import COUNTRIES, LANGUAGES, SHORT_GENRES, TV_GENRES, crew_groups
from .text import film_key, norm

COUNTRY_CODES = {name: code for code, name in COUNTRIES.items()}
COUNTRY_CODES["Côte d’Ivoire"] = "CI"


@dataclass(slots=True, eq=False)
class Film:
    key: str
    name: str
    year: int | None
    slug: str | None = None
    kind: str | None = None  # movie or tv, TMDB numbers them separately
    tmdb: int | None = None
    how: str = ""  # where the match came from
    doubt: str = ""  # why the owner should have a look at it
    seen: bool = False
    rating: float | None = None
    liked: bool = False
    # from TMDB, or from the dataset when TMDB does not have it
    poster: str | None = None
    backdrop: str | None = None
    released: str = ""
    minutes: int = 0
    genres: list = field(default_factory=list)
    countries: list = field(default_factory=list)
    language: str = ""
    cast: list = field(default_factory=list)
    directors: list = field(default_factory=list)
    crew: dict = field(default_factory=dict)
    studios: list = field(default_factory=list)
    collection: tuple | None = None
    tmdb_votes: int = 0
    tmdb_score: float = 0
    tmdb_names: tuple = ()  # title, original title and date over there
    # from the dataset
    avg: float | None = None
    votes: int = 0
    themes: list = field(default_factory=list)
    nanos: list = field(default_factory=list)

    @property
    def link(self):
        if self.slug:
            return f"https://letterboxd.com/film/{self.slug}/"
        if self.kind == "movie" and self.tmdb:
            return f"https://letterboxd.com/tmdb/{self.tmdb}/"
        return ""

    @property
    def score(self):
        """For putting films in order: Letterboxd's average, or TMDB's while a film is too new for the dataset."""
        return self.avg if self.avg is not None else (self.tmdb_score / 2 if self.tmdb_votes >= 50 else 0)


@dataclass(slots=True, eq=False)
class Entry:
    id: int
    film: Film
    day: str  # plain text YYYY-MM-DD, exactly as Letterboxd gives it, never converted
    rating: float | None
    rewatch: bool
    review: bool


class Library:
    def __init__(self, settings, state, dataset, tmdb, lists):
        self.settings, self.state, self.dataset, self.tmdb, self.lists = settings, state, dataset, tmdb, lists
        self.films = {}  # seen films by key
        self.others = {}  # films that are only shown, by slug or TMDB number
        self.filled = set()  # films that have their details
        self.persons = {}  # one entry per person, shared by all films, to save memory
        self.entries = []
        self.list_ids = lists.ids() if lists else {}
        self.extra_ids = self._extra_ids()
        self.fixes = {r["film"]: (r["kind"], r["tmdb"]) for r in state.rows("SELECT * FROM fix")}
        self.accepted = {r[0] for r in state.rows("SELECT film FROM accepted")}
        self.people = dataset.people() if dataset.ready else {}
        self.from_feed = {}  # film key -> the name it had while it was only known from the feed
        self.liked_in_zip = {str(r[0]) for r in state.rows("SELECT id FROM zip_film WHERE liked=1")}
        self._load_films()
        self._load_entries()
        self._index()

    def _extra_ids(self):
        try:
            raw = json.loads((self.settings.data / "extra-tmdb-ids.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {slug: ("movie", v["tmdb_id"]) if v.get("tmdb_id") else ("tv", v["tmdb_tv_id"]) for slug, v in raw.items()}

    # ---- which film is it -----------------------------------------------------
    def _own_slugs(self):
        """name|year -> slugs, from the owner's own lists and the other list files."""
        mine, all_files = {}, {}
        for one in self.lists.mine.values() if self.lists else []:
            for item in one.items:
                if item.slug:
                    mine.setdefault(film_key(item.title, item.year), set()).add(item.slug)
        for one in self.lists.rings.values() if self.lists else []:
            for item in one.items:
                if item.slug:
                    all_files.setdefault(film_key(item.title, item.year), set()).add(item.slug)
        return mine, all_files

    def ids_for(self, slug):
        """(kind, number) for a film on Letterboxd, or (None, None)."""
        if slug in self.list_ids:
            return self.list_ids[slug]
        row = self.dataset.by_slug(slug)
        if row:
            return "movie", row["tmdb"]
        return self.extra_ids.get(slug, (None, None))

    def _load_films(self):
        mine, others = self._own_slugs()
        searched = self.state.get("searched", {})
        used = set()
        for r in self.state.rows("SELECT * FROM zip_film ORDER BY id"):
            film = Film(str(r["id"]), r["name"], r["year"], seen=True, rating=r["rating"], liked=bool(r["liked"]))
            key = film_key(r["name"], r["year"])
            rows = [row for row in self.dataset.by_key(key) if row["slug"] not in used]
            listed = [s for s in mine.get(key, ()) if s not in used]
            if len(listed) == 1:  # the owner's own list says which film it is
                film.slug, film.how = listed[0], "own list"
            elif rows:
                film.slug, film.how = rows[0]["slug"], "dataset"
                if len(rows) > 1 and (rows[1]["votes"] or 0) > 0.05 * (rows[0]["votes"] or 1):
                    film.doubt = f"{len(rows)} films have this name and year. The best known one was taken."
            elif len(found := [s for s in others.get(key, ()) if s not in used]) == 1:
                film.slug, film.how = found[0], "list"
            if film.slug:
                used.add(film.slug)
                film.kind, film.tmdb = self.ids_for(film.slug)
            if not film.tmdb and film.key in searched:
                film.kind, film.tmdb = searched[film.key] or (None, None)
                film.how = film.how or "search"
            self._apply_fix(film)
            if not film.tmdb and not film.doubt:
                film.doubt = "This film was not found on TMDB."
            self.films[film.key] = film

    def _kept_as(self, film, kept):
        """The name under which the owner's word about a film was saved, or None.

        A film from the feed is saved under its link name. With the next export it gets a number, and must still be found.
        """
        names = (film.key, self.from_feed.get(film.key), f"slug:{film.slug}", f"name:{film_key(film.name, film.year)}")
        return next((n for n in names if n in kept), None)

    def _apply_fix(self, film, sure=False):
        """sure: the feed says which page on Letterboxd it is, so only the TMDB number is corrected."""
        name = self._kept_as(film, self.fixes)
        if name:
            fix = self.fixes[name]
            if (film.kind, film.tmdb) != fix and not sure:
                row = self.dataset.by_tmdb(fix[1]) if fix[0] == "movie" else None
                film.slug = row["slug"] if row else None
            (film.kind, film.tmdb), film.how, film.doubt = fix, "fixed by you", ""
        elif self._kept_as(film, self.accepted):
            film.doubt = ""

    def _load_entries(self):
        made = (self.state.get("zip") or {}).get("made", "")
        gone = {r[0] for r in self.state.rows("SELECT id FROM gone_entry")}
        # Feed rows count when they were seen after the zip was made. Otherwise the zip knows better,
        # but older rows still tell exactly which film it was.
        every = {r["id"]: r for r in self.state.rows("SELECT * FROM feed_entry")}
        feed = {number: r for number, r in every.items() if r["last_seen"] > made and number not in gone}
        by_name = {}
        for film in self.films.values():
            by_name.setdefault((film.name, film.year), []).append(film)
        turn, rows = {}, []
        for r in self.state.rows("SELECT * FROM zip_entry ORDER BY id"):
            same = by_name.get((r["name"], r["year"]))
            if r["id"] in gone:
                if r["id"] in every and same and len(same) == 1:  # the entry was deleted, but the film is still marked as watched
                    self._identify(same[0], every[r["id"]])
                continue
            if not same:
                film = Film(f"name:{film_key(r['name'], r['year'])}", r["name"], r["year"], seen=True, rating=r["rating"])
                self.films[film.key] = film
                by_name[(r["name"], r["year"])] = same = [film]
            place = turn[r["name"], r["year"]] = turn.get((r["name"], r["year"]), -1) + 1
            film = same[place % len(same)]
            new = feed.pop(r["id"], None)
            rows.append((r["id"], film, new or r))
            if new is not None:
                self._from_feed(film, new)
            elif r["id"] in every:
                self._identify(film, every[r["id"]])
        by_slug = {f.slug: f for f in self.films.values() if f.slug}
        by_tmdb = {(f.kind, f.tmdb): f for f in self.films.values() if f.tmdb}
        by_key = {}
        for film in self.films.values():
            by_key.setdefault(film_key(film.name, film.year), film)
        for r in sorted(feed.values(), key=lambda r: r["id"]):
            film = by_slug.get(r["slug"]) or by_tmdb.get((r["kind"], r["tmdb"])) or by_key.get(film_key(r["name"], r["year"]))
            if film is None:
                film = Film(f"slug:{r['slug']}" if r["slug"] else f"name:{film_key(r['name'], r['year'])}", r["name"], r["year"], seen=True, how="feed")
                self.films[film.key] = film
                by_key[film_key(film.name, film.year)] = film
            self._from_feed(film, r)
            if film.slug:
                by_slug[film.slug] = film
            if film.tmdb:
                by_tmdb[film.kind, film.tmdb] = film
            rows.append((r["id"], film, r))
        # The order of the diary: by day, then in the order the films were logged.
        rows.sort(key=lambda row: (row[2]["watched"], row[0]))
        self.entries = [Entry(i, film, r["watched"], r["rating"], bool(r["rewatch"]), bool(r["review"])) for i, film, r in rows]

    def _from_feed(self, film, r):
        """The feed knows the exact film, the newest rating and the like."""
        self._identify(film, r)
        if r["rating"] is not None:
            film.rating = r["rating"]
        if film.key not in self.liked_in_zip:  # the feed can miss a like that was given later
            film.liked = bool(r["liked"])

    def _identify(self, film, r):
        """Which film it is, according to the feed."""
        if r["slug"]:
            if film.slug and film.slug != r["slug"]:  # it was taken for another film, so that number is wrong too
                film.kind = film.tmdb = None
            film.slug = r["slug"]
            self.from_feed[film.key] = f"slug:{r['slug']}"
        if r["tmdb"]:
            film.kind, film.tmdb = r["kind"], r["tmdb"]
        elif film.slug and not film.tmdb:
            film.kind, film.tmdb = self.ids_for(film.slug)
        film.doubt = "" if film.tmdb else "This film was not found on TMDB."
        self._apply_fix(film, sure=bool(r["slug"]))

    def _index(self):
        self.by_slug = {f.slug: f for f in self.films.values() if f.slug}
        self.by_tmdb = {(f.kind, f.tmdb): f for f in self.films.values() if f.tmdb}
        self.by_key = {}
        for film in self.films.values():
            self.by_key.setdefault(film_key(film.name, film.year), film)

    def find(self, slug=None, kind=None, tmdb=None):
        """The seen film with this link name or TMDB number, or None."""
        return self.by_slug.get(slug) or (self.by_tmdb.get((kind, tmdb)) if tmdb else None)

    def from_item(self, item):
        """The film for one line of a list. Unseen films get a Film of their own."""
        kind, tmdb = (item.kind, item.tmdb) if item.tmdb else self.ids_for(item.slug) if item.slug else (None, None)
        film = self.find(item.slug, kind, tmdb)
        if film is None and not item.slug and not tmdb:
            film = self.by_key.get(film_key(item.title, item.year))
        return film or self.other(item.title, item.year, item.slug, kind, tmdb)

    def other(self, title, year, slug, kind, tmdb):
        key = slug or f"{kind}/{tmdb}"
        if key not in self.others:
            self.others[key] = Film(f"other:{key}", title, year, slug, kind, tmdb)
        return self.others[key]

    def is_seen(self, item):
        """Like from_item, but only answers yes or no."""
        kind, tmdb = (item.kind, item.tmdb) if item.tmdb else self.ids_for(item.slug) if item.slug else (None, None)
        film = self.find(item.slug, kind, tmdb)
        if film is None and not item.slug and not tmdb:
            film = self.by_key.get(film_key(item.title, item.year))
        return film is not None

    # ---- details ----------------------------------------------------------------
    def search_missing(self):
        """Looks on TMDB for seen films without a number. The answer is remembered, also when there is none."""
        searched = self.state.get("searched", {})
        for film in self.films.values():
            if film.tmdb:
                continue
            if film.key not in searched:
                found = self.tmdb.search(film.name, film.year)
                searched[film.key] = list(found) if found else None
            if searched[film.key]:
                film.kind, film.tmdb = searched[film.key]
                film.how, film.doubt = film.how or "search", ""
        self.state.set("searched", searched)
        self._index()

    def fill(self, films):
        """Copies the details from tmdb.db and dataset.db into the films."""
        limit = self.settings.limits["cast_names_per_film"]
        for film in films:
            if film.key in self.filled:
                continue
            self.filled.add(film.key)
            row = self.dataset.by_slug(film.slug) if film.slug else None
            if row is None and film.kind == "movie" and film.tmdb:
                row = self.dataset.by_tmdb(film.tmdb)
                if row and not film.slug:
                    film.slug = row["slug"]
            if row:
                film.avg, film.votes = row["avg"], row["votes"] or 0
                film.themes, film.nanos = json.loads(row["themes"] or "[]"), json.loads(row["nanos"] or "[]")
            details = self.tmdb.film(film.kind, film.tmdb)
            if details:
                self._from_tmdb(film, details, limit)
            if row:
                self._from_dataset(film, row)

    def _from_tmdb(self, film, d, limit):
        person = lambda number, name, photo: self.persons.setdefault(number, (number, name, photo))
        film.poster, film.backdrop, film.released, film.minutes = d["poster"], d["backdrop"], d["date"], d["minutes"]
        film.genres = [SHORT_GENRES.get(g, g) for name in d["genres"] for g in TV_GENRES.get(name, [name])]
        film.countries = [c for c in d["countries"] if c in COUNTRIES]
        film.language = LANGUAGES.get(d["language"], "")
        film.cast = list({p[0]: person(p[0], p[1], p[3]) for p in d["cast"][:limit] if p[1] and "uncredited" not in p[2].lower()}.values())
        directors, crew = {}, {}
        for number, name, job, department, photo in d["crew"]:
            if not name:
                continue
            if job == "Director":
                directors[number] = person(number, name, photo)
            for group in crew_groups(job, department):
                crew.setdefault(group, {})[number] = person(number, name, photo)
        film.directors = list(directors.values())
        film.crew = {group: list(people.values()) for group, people in crew.items()}
        film.studios = [tuple(s) for s in {s[0]: s for s in d["studios"] if s[1]}.values()]
        film.collection = tuple(d["collection"]) if d["collection"] else None
        film.tmdb_votes, film.tmdb_score = d["votes"], d["score"]
        film.tmdb_names = (d["title"], d["original"], d["date"])

    @staticmethod
    def _from_dataset(film, row):
        """Fills the holes TMDB left open."""
        film.minutes = film.minutes or row["minutes"] or 0
        film.released = film.released or row["released"] or ""
        film.genres = film.genres or [SHORT_GENRES.get(g, g) for g in json.loads(row["genres"] or "[]")]
        film.countries = film.countries or [COUNTRY_CODES[c] for c in json.loads(row["countries"] or "[]") if c in COUNTRY_CODES]
        if not film.language:
            spoken = json.loads(row["languages"] or "[]")
            film.language = LANGUAGES.get("en" if "en" in spoken else spoken[0] if spoken else "", "")
        film.directors = film.directors or [(f"name:{n}", n, None) for n in json.loads(row["directors"] or "[]")]

    def check_titles(self):
        """Marks films whose TMDB page has another title and another year: probably the wrong film."""
        for film in self.films.values():
            if film.tmdb and self.tmdb.is_missing(film.kind, film.tmdb):
                film.doubt = film.doubt or "TMDB no longer has this film under its old number."
            if not film.tmdb_names or film.how == "fixed by you" or self._kept_as(film, self.accepted):
                continue
            title, original, date = film.tmdb_names
            year = int(date[:4]) if date[:4].isdigit() else None
            if norm(film.name) not in (norm(title), norm(original)) and film.year and year and abs(film.year - year) > 1:
                film.doubt = f"TMDB says: {title} ({year})."

    def doubtful(self):
        return sorted((f for f in self.films.values() if f.doubt), key=lambda f: f.name)
