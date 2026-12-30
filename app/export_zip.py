"""Reads the export zip from letterboxd.com/settings/data and puts it in state.db.

Only what the pages need is kept. Comments, the bio, the e-mail address, review
texts and deleted entries are never read into the database.
"""

import csv
import datetime as dt
import io
import re
import zipfile

from .settings import Problem
from .text import code_to_id

NEEDED = ("profile.csv", "watched.csv", "diary.csv", "ratings.csv")
MAX_UNPACKED = 200 * 1024 * 1024
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _open(path):
    try:
        archive = zipfile.ZipFile(path)
        infos = archive.infolist()
    except (zipfile.BadZipFile, OSError):
        raise Problem("This file is not a working zip. Download a new export and try again.")
    if sum(i.file_size for i in infos) > MAX_UNPACKED or len(infos) > 5000:
        raise Problem("This zip is far too big to be a Letterboxd export.")
    # The files can sit in the top folder or in one folder inside the zip.
    names = {i.filename for i in infos}
    roots = [n[: -len("profile.csv")] for n in names if n == "profile.csv" or (n.endswith("/profile.csv") and n.count("/") == 1)]
    if not roots:
        raise Problem("This zip is not a Letterboxd export: profile.csv is missing.")
    root = roots[0]
    missing = [n for n in NEEDED if root + n not in names]
    if missing:
        raise Problem("This export is incomplete. Missing: " + ", ".join(missing))
    return archive, root, infos


def _rows(archive, name, skip_to=None):
    try:
        text = archive.read(name).decode("utf-8-sig")
    except KeyError:
        return []
    except (zipfile.BadZipFile, OSError, UnicodeDecodeError, RuntimeError):
        raise Problem(f"{name} in this zip is damaged. Download a new export and try again.")
    if skip_to:
        start = text.find(skip_to)
        text = text[start:] if start >= 0 else ""
    return list(csv.DictReader(io.StringIO(text)))


def _year(value):
    return int(value) if value and value.isdigit() else None


def _rating(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0.5 <= number <= 5 else None


def _made(path, name, infos):
    """When the zip was made, in UTC. The file name says it, otherwise the files inside do (New Zealand time)."""
    found = re.search(r"(20\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d\d)-utc", name or getattr(path, "name", ""))
    if found:
        return dt.datetime(*map(int, found.groups()), tzinfo=dt.timezone.utc).isoformat(timespec="seconds")
    newest = max(i.date_time for i in infos)
    try:
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("Pacific/Auckland")
    except Exception:
        zone = dt.timezone(dt.timedelta(hours=12))
    made = dt.datetime(*newest, tzinfo=zone).astimezone(dt.timezone.utc)
    return min(made, dt.datetime.now(dt.timezone.utc)).isoformat(timespec="seconds")


def read(path, username, name=None):
    archive, root, infos = _open(path)
    with archive:
        profile = _rows(archive, root + "profile.csv")
        owner = (profile[0].get("Username") or "").strip() if profile else ""
        if owner.lower() != username.lower():
            raise Problem(f"This export belongs to another member ({owner or 'unknown'}), not to {username}.")
        films, entries = {}, {}
        for r in _rows(archive, root + "watched.csv"):
            films[code_to_id(r["Letterboxd URI"])] = [r["Name"], _year(r["Year"]), r["Date"], None, 0]
        for r in _rows(archive, root + "ratings.csv"):
            film = films.setdefault(code_to_id(r["Letterboxd URI"]), [r["Name"], _year(r["Year"]), r["Date"], None, 0])
            film[3] = _rating(r["Rating"])
        for r in _rows(archive, root + "likes/films.csv"):
            number = code_to_id(r["Letterboxd URI"])
            if number in films:
                films[number][4] = 1
        reviewed = {r["Letterboxd URI"] for r in _rows(archive, root + "reviews.csv")}
        for r in _rows(archive, root + "diary.csv"):
            day = r["Watched Date"] or r["Date"]
            if not DATE.match(day):
                raise Problem(f"The diary has a date that cannot be read: {day!r}")
            entries[code_to_id(r["Letterboxd URI"])] = [
                r["Name"], _year(r["Year"]), day, r["Date"], _rating(r["Rating"]),
                int(r["Rewatch"] == "Yes"), int(r["Letterboxd URI"] in reviewed),
            ]
        lists = {}
        for info in infos:
            if info.filename.startswith(root + "lists/") and info.filename.endswith(".csv"):
                head = _rows(archive, info.filename, skip_to="Date,Name,Tags,URL,Description")
                if head and head[0].get("URL"):
                    lists[head[0]["URL"].rsplit("/", 1)[-1]] = [head[0]["Name"], (head[0].get("Description") or "").strip()]
    if not films or not entries:
        raise Problem("This export has no films in it.")
    return {"made": _made(path, name, infos), "films": films, "entries": entries, "lists": lists}


def load(state, path, username, name=None, force=False):
    """Checks the zip first, then replaces the old one in a single step."""
    new = read(path, username, name)
    old = state.get("zip")
    if old and not force:
        if new["made"] < old["made"]:
            raise Problem(f"This export is older ({new['made'][:10]}) than the one already in use ({old['made'][:10]}).")
        if len(new["films"]) < old["films"] * 0.8:
            raise Problem(f"This export has only {len(new['films'])} films, the last one had {old['films']}. It looks incomplete, so nothing was changed.")
    with state.db as db:
        db.execute("DELETE FROM zip_film")
        db.execute("DELETE FROM zip_entry")
        db.execute("DELETE FROM zip_list")
        db.executemany("INSERT INTO zip_film VALUES(?,?,?,?,?,?)", ([k, *v] for k, v in new["films"].items()))
        db.executemany("INSERT INTO zip_entry VALUES(?,?,?,?,?,?,?,?)", ([k, *v] for k, v in new["entries"].items()))
        db.executemany("INSERT INTO zip_list VALUES(?,?,?)", ([k, *v] for k, v in new["lists"].items()))
        db.execute("DELETE FROM gone_entry WHERE seen <= ?", (new["made"],))
    facts = {"made": new["made"], "films": len(new["films"]), "entries": len(new["entries"])}
    state.set("zip", facts)
    state.set("feed_gap", None)
    return facts
