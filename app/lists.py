"""The owner's own list files: the 20 rings, the public lists with tags, and the watchlist.

Sherboxd only reads these files. A copy of every good file is kept, so a broken
or half-written file never damages the pages.
"""

import html
import json
import re
import shutil
from dataclasses import dataclass, field

from .text import norm


@dataclass(slots=True)
class Item:
    """One film in a list."""

    title: str
    year: int | None
    slug: str | None
    kind: str | None
    tmdb: int | None


@dataclass(slots=True)
class FilmList:
    file: str
    name: str
    link: str
    items: list
    tags: list = field(default_factory=list)
    ranked: bool = False
    created: str = ""
    about: str = ""


def _number(value):
    return value if isinstance(value, int) and value > 0 else None


def parse(text, file):
    """Reads one list file. Returns None when it is empty, broken or incomplete."""
    try:
        data = json.loads(text)
        films = data["films"]
        if not isinstance(films, list) or data.get("total") != len(films):
            return None
        items = []
        for f in films:
            movie, show = _number(f.get("tmdb_id")), _number(f.get("tmdb_tv_id"))
            items.append(Item(str(f["title"]), _number(f.get("year")), f.get("slug") or None,
                              "movie" if movie else "tv" if show else None, movie or show))
        link = data.get("link") or ""
        return FilmList(file, str(data.get("name") or ""), link if link.startswith("https://letterboxd.com/") else "", items,
                        [str(t).strip().lower() for t in data.get("tags") or []], bool(data.get("ranked")), str(data.get("created") or "")[:10])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class ListFiles:
    def __init__(self, settings, state=None):
        self.settings = settings
        self.copies = settings.data / "list-copies"
        self.rings = self._folder("data")
        self.mine = self._folder("my-lists", follow_removals=True)
        self.watchlist = self._one(settings.lists / "profile" / "watchlist.json", self.copies / "profile" / "watchlist.json")
        if state is not None:
            self._descriptions(state)

    def _one(self, source, copy):
        found = None
        try:
            found = parse(source.read_text(encoding="utf-8"), source.name)
        except (OSError, UnicodeDecodeError):
            pass
        if found and found.items:
            copy.parent.mkdir(parents=True, exist_ok=True)
            if not copy.is_file() or copy.read_bytes() != source.read_bytes():
                shutil.copyfile(source, copy)
            return found
        try:
            return parse(copy.read_text(encoding="utf-8"), copy.name)
        except (OSError, UnicodeDecodeError):
            return found

    def _folder(self, name, follow_removals=False):
        source, copy = self.settings.lists / name, self.copies / name
        here = {p.name for p in source.glob("*.json")} if source.is_dir() else set()
        kept = {p.name for p in copy.glob("*.json")} if copy.is_dir() else set()
        if follow_removals and len(here) >= max(1, len(kept) // 2):
            # A list that is deleted or made private loses its file. It must leave the pages too.
            for gone in kept - here:
                (copy / gone).unlink(missing_ok=True)
            kept &= here
        out = {}
        for file in sorted(here | kept):
            found = self._one(source / file, copy / file)
            if found:
                out[file] = found
        return out

    def _descriptions(self, state):
        """List texts are only in the zip and the feed, not in the list files."""
        by_name = {norm(r["name"]): r["about"] for r in state.rows("SELECT name, about FROM zip_list")}
        by_link = {r["link"]: r["about"] for r in state.rows("SELECT link, about FROM list_about")}
        for one in self.mine.values():
            one.about = plain(by_link.get(one.link) or by_name.get(norm(one.name)) or "")

    def tagged(self, tag):
        """All public lists with this tag, newest first."""
        found = [one for one in self.mine.values() if tag in one.tags and one.items]
        return sorted(found, key=lambda one: (one.created, one.name), reverse=True)

    def ids(self):
        """slug -> (kind, TMDB number) for every film in every file."""
        out = {}
        for one in [*self.rings.values(), *self.mine.values(), *([self.watchlist] if self.watchlist else [])]:
            for item in one.items:
                if item.slug and item.tmdb:
                    out[item.slug] = (item.kind, item.tmdb)
        return out


def plain(text, limit=150):
    """A list description as one short line of plain text."""
    text = re.sub(r"<a\b[^>]*>[^<]*\blist\.?\s*</a>", "", text, flags=re.I)  # links like "Original list"
    text = re.sub(r"<br[^>]*>|</p>|<li[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[\u2705\u2611\u2b1b\u2b1c\u25a0-\u25ff\ufe0f]{2,}:?|[_=\-*~]{3,}", " ", text)  # rows of tick boxes and lines
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    lines = [line for line in lines if line and not re.match(r"^[\w /]{0,30}:\s*-?$", line)]
    out = ""
    for line in lines:
        out += (" " if out[-1:] in ".!?…" else " · ") + line if out else line
    if len(out) <= limit:
        return out
    return out[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:·-") + "…"


def watchlist_changes(state, watchlist, logged, today):
    """Compares the watchlist with the last look. logged is {slug: day watched} for all diary films.

    A film that left the list and is in the diary was watched. Otherwise it was only removed.
    """
    if not watchlist:
        return
    new = {i.slug: i for i in watchlist.items if i.slug}
    old = {r["slug"] for r in state.rows("SELECT slug FROM watchlist")}
    start = state.get("watchlist_since")
    with state.db as db:
        if start:
            for slug in new.keys() - old:
                db.execute("INSERT OR IGNORE INTO watchlist_change VALUES(?,?,'added')", (today, slug))
            for slug in old - new.keys():
                day = logged.get(slug)
                recent = day and day >= start
                db.execute("INSERT OR IGNORE INTO watchlist_change VALUES(?,?,?)", (day if recent else today, slug, "watched" if recent else "removed"))
        db.execute("DELETE FROM watchlist")
        db.executemany("INSERT INTO watchlist VALUES(?,?,?)", ((i.slug, i.title, i.year) for i in new.values()))
    if not start:
        state.set("watchlist_since", today)


def watchlist_year(state, year):
    """(watched from the list, added to it) in one year, or None when the count did not run the whole year."""
    start = state.get("watchlist_since")
    if not start or start > f"{year}-01-07":
        return None
    rows = dict(state.rows("SELECT what, count(*) FROM watchlist_change WHERE substr(day,1,4)=? GROUP BY what", (str(year),)))
    return rows.get("watched", 0), rows.get("added", 0)
