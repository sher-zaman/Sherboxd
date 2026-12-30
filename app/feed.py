"""The public RSS feed: the ten newest diary entries, read every two hours."""

import datetime as dt
import html
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from . import VERSION
from .settings import Problem

NS = {"lb": "https://letterboxd.com", "tmdb": "https://themoviedb.org"}
MAX_BYTES = 5 * 1024 * 1024


def fetch(settings):
    agent = f"Sherboxd/{VERSION} (+{settings.site}; personal stats page of {settings.username})"
    request = urllib.request.Request(settings.feed_url, headers={"User-Agent": agent, "Accept": "application/rss+xml, application/xml"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            body = answer.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise Problem(f"The Letterboxd feed answered with error {error.code}. Trying again in two hours.")
    except (urllib.error.URLError, OSError):
        raise Problem("The Letterboxd feed could not be reached. Trying again in two hours.")
    if len(body) > MAX_BYTES:
        raise Problem("The Letterboxd feed is much bigger than expected, so it was skipped.")
    return body


def parse(body):
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise Problem("The Letterboxd feed looks wrong, so it was skipped.")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise Problem("The Letterboxd feed could not be read. Trying again in two hours.")
    entries, lists = [], []
    for item in root.iterfind("./channel/item"):
        def text(tag):
            found = item.find(tag, NS)
            return (found.text or "").strip() if found is not None and found.text else ""

        guid, link = text("guid"), text("link")
        found = re.search(r"letterboxd-(watch|review|list)-(\d+)", guid)
        if not found:
            continue
        what, number = found.group(1), int(found.group(2))
        if what == "list":
            lists.append((link.rstrip("/") + "/", _about(text("description"))))
            continue
        day = text("lb:watchedDate")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
            continue
        slug = re.search(r"/film/([^/]+)/", link + "/")
        movie, show = text("tmdb:movieId"), text("tmdb:tvId")
        rating = text("lb:memberRating")
        try:
            logged = parsedate_to_datetime(text("pubDate")).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            logged = ""
        entries.append({
            "id": number,
            "name": text("lb:filmTitle"),
            "year": int(text("lb:filmYear")) if text("lb:filmYear").isdigit() else None,
            "slug": slug.group(1) if slug else None,
            "kind": "movie" if movie.isdigit() else "tv" if show.isdigit() else None,
            "tmdb": int(movie) if movie.isdigit() else int(show) if show.isdigit() else None,
            "watched": day,
            "logged": logged,
            "rating": float(rating) if re.match(r"^[0-5](\.\d)?$", rating) and float(rating) > 0 else None,
            "rewatch": int(text("lb:rewatch") == "Yes"),
            "liked": int(text("lb:memberLike") == "Yes"),
            "review": int(what == "review"),
        })
    return entries, lists


def _about(description):
    """The text of a list in the feed, without its films."""
    text = re.sub(r"<ul>.*?</ul>", " ", description, flags=re.S)
    text = re.sub(r"<p>\s*\.\.\.plus .*?</p>", " ", text, flags=re.S)
    text = re.sub(r"<(br|/p)[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"[ \t]+", " ", text).strip()


def store(state, entries, lists, now=None):
    """Adds new entries, updates changed ones, notices deleted ones. True if anything changed."""
    now = now or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if not entries:
        return False
    known = {r["id"]: r for r in state.rows("SELECT * FROM feed_entry")}
    in_zip = {r[0] for r in state.rows("SELECT id FROM zip_entry")}
    gone = {r[0] for r in state.rows("SELECT id FROM gone_entry")}
    ids = {e["id"] for e in entries}
    changed = False
    fields = ("name", "year", "slug", "kind", "tmdb", "watched", "logged", "rating", "rewatch", "liked", "review")
    with state.db as db:
        for e in entries:
            old = known.get(e["id"])
            if old is None or any(old[f] != e[f] for f in fields) or e["id"] in gone:
                changed = True
            first = old["first_seen"] if old else now
            db.execute(
                "INSERT OR REPLACE INTO feed_entry VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (e["id"], *(e[f] for f in fields), first, now),
            )
            db.execute("DELETE FROM gone_entry WHERE id=?", (e["id"],))
        # The feed always holds the newest entries. If a known entry should be in this range,
        # by number and by date, but is not there any more, the owner deleted it on Letterboxd.
        days = {r["id"]: r["watched"] for r in state.rows("SELECT id, watched FROM zip_entry UNION SELECT id, watched FROM feed_entry")}
        first_day = min(e["watched"] for e in entries)
        for number, day in days.items():
            if number > min(ids) and day > first_day and number not in ids and number not in gone:
                db.execute("INSERT OR REPLACE INTO gone_entry VALUES(?,?)", (number, now))
                changed = True
        for link, about in lists:
            old = db.execute("SELECT about FROM list_about WHERE link=?", (link,)).fetchone()
            if old is None or old[0] != about:
                db.execute("INSERT OR REPLACE INTO list_about VALUES(?,?)", (link, about))
                changed = True
    # Ten entries fit in the feed. If none of them was known, some may have been missed.
    if (known or in_zip) and not ids & (set(known) | in_zip):
        state.set("feed_gap", now)
    state.set("feed_seen", now)
    return changed
