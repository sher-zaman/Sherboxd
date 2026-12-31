"""Film details, people, collections and pictures from TMDB, kept in tmdb.db.

TMDB allows keeping its data for up to six months, so everything here is
fetched again long before that.
"""

import datetime as dt
import gzip
import http.client
import json
import random
import socket
import sqlite3
import threading
import time
import urllib.parse
import zlib
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed

from . import VERSION
from .settings import Problem

DAY = 86400
KEEP = 150 * DAY  # never older than five months
KEEP_NEW = 7 * DAY  # new and coming films change often
KEEP_COLLECTION = 14 * DAY
LIMIT = 175 * DAY  # after this it has to go, also when TMDB cannot be reached
KEEP_MISSING = 7 * DAY
MAX_CAST = 60


class Missing(Exception):
    """TMDB does not know this number."""


class Tmdb:
    def __init__(self, settings, key=None, workers=8, per_second=35):
        self.settings = settings
        self.key = key
        self.workers = workers
        self.gap = 1 / per_second
        self.next_slot = 0.0
        self.lock = threading.Lock()
        self.local = threading.local()
        self.requests = 0
        url = urllib.parse.urlsplit(settings.tmdb_api)
        self.secure, self.host, self.base = url.scheme == "https", url.netloc, url.path.rstrip("/")
        settings.data.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(settings.data / "tmdb.db", timeout=30)
        self.db.execute("CREATE TABLE IF NOT EXISTS item(id TEXT PRIMARY KEY, body BLOB, fetched INTEGER, fresh_until INTEGER)")
        # when each thing was fetched and until when it is fresh, and if TMDB had an answer
        self.dates = {r[0]: (r[1], r[2], bool(r[3])) for r in self.db.execute("SELECT id, fetched, fresh_until, body IS NOT NULL FROM item")}
        self.odd = []  # answers that could not be used
        self.asked = set()  # everything the pages use

    # ---- talking to TMDB ----------------------------------------------------
    def _wait(self):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot)
            self.next_slot = slot + self.gap
            self.requests += 1
        if slot > now:
            time.sleep(slot - now)

    def _connection(self):
        if getattr(self.local, "connection", None) is None:
            kind = http.client.HTTPSConnection if self.secure else http.client.HTTPConnection
            self.local.connection = kind(self.host, timeout=30)
        return self.local.connection

    def _drop(self):
        connection = getattr(self.local, "connection", None)
        if connection is not None:
            connection.close()
        self.local.connection = None

    def ask(self, path, **params):
        if not self.key:
            raise Problem("No TMDB key.")
        headers = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": f"Sherboxd/{VERSION}"}
        if self.key.count(".") == 2:  # the long read token also works
            headers["Authorization"] = "Bearer " + self.key
        else:
            params["api_key"] = self.key
        target = f"{self.base}{path}?{urllib.parse.urlencode(params)}"
        for attempt in range(6):
            self._wait()
            try:
                connection = self._connection()
                connection.request("GET", target, headers=headers)
                answer = connection.getresponse()
                body = answer.read()
            except (http.client.HTTPException, ConnectionError, socket.timeout, OSError):
                self._drop()
                time.sleep(min(2**attempt * 0.5, 10) + random.random() / 2)
                continue
            if answer.status == 200:
                if answer.getheader("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return json.loads(body)
            if answer.status == 404:
                raise Missing(path)
            if answer.status == 401:
                raise Problem("TMDB does not accept the key. Check it and save it again.")
            wait = answer.getheader("Retry-After")
            time.sleep(min(float(wait), 30) if wait and wait.isdigit() else min(2**attempt, 15))
        raise Problem("TMDB is not answering at the moment. Trying again at the next update.")

    # ---- the store ------------------------------------------------------------
    def _save(self, name, body, keep):
        now = int(time.time())
        self.dates[name] = (now, now + keep, body is not None)
        packed = zlib.compress(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()) if body is not None else None
        self.db.execute("INSERT OR REPLACE INTO item VALUES(?,?,?,?)", (name, packed, now, now + keep))

    def _get(self, name):
        if not self.dates.get(name, (0, 0, False))[2]:
            return None
        return json.loads(zlib.decompress(self.db.execute("SELECT body FROM item WHERE id=?", (name,)).fetchone()[0]))

    def film(self, kind, number):
        return self._get(f"{kind}/{number}") if kind and number else None

    def collection(self, number):
        return self._get(f"collection/{number}")

    def pictures(self, kind, number):
        return self._get(f"{kind}/{number}/pictures") or []

    def is_missing(self, kind, number):
        found = self.dates.get(f"{kind}/{number}")
        return bool(found) and not found[2]

    # ---- fetching ---------------------------------------------------------------
    def fetch(self, names, refresh_limit=None, tell=None):
        """Gets everything in names that is missing or too old. Old data stays when TMDB fails.

        names look like movie/238, tv/46434, collection/230 or movie/238/pictures.
        """
        now = time.time()
        absent, stale = [], []
        names = dict.fromkeys(names)
        self.asked.update(names)
        for name in names:
            found = self.dates.get(name)
            if found is None:
                absent.append(name)
            elif found[1] < now:
                stale.append((found[0], name))
        stale = [name for _, name in sorted(stale)]
        if refresh_limit is not None:
            must = [n for n in stale if now - self.dates[n][0] > KEEP + 20 * DAY]
            stale = must + [n for n in stale if n not in set(must)][: max(0, refresh_limit - len(must))]
        jobs, problem, done = absent + stale, None, 0
        if not jobs:
            return 0
        with ThreadPoolExecutor(self.workers) as pool:
            waiting = {pool.submit(self._one, name): name for name in jobs}
            for future in as_completed(waiting):
                name = waiting[future]
                try:
                    body, keep = future.result()
                    self._save(name, body, keep)
                    done += 1
                except Problem as error:
                    if problem is None:
                        problem = error
                        for other in waiting:
                            other.cancel()
                except CancelledError:
                    pass
                except Exception as error:  # an answer with an unknown shape must not stop the others
                    self.odd.append(f"{name} ({type(error).__name__}: {error})")
                if done % 200 == 0:
                    self.db.commit()
                if tell and done and done % 250 == 0:
                    tell(f"{done} of {len(jobs)}")
        self.db.commit()
        if problem and done < len(jobs):
            raise problem
        return done

    def forget(self):
        """Throws away old things that no page uses any more. Call it after everything was fetched."""
        old = [name for name, (fetched, _, _) in self.dates.items() if name not in self.asked and fetched < time.time() - KEEP]
        for name in old:
            del self.dates[name]
        with self.db:
            self.db.executemany("DELETE FROM item WHERE id=?", ((name,) for name in old))
        return len(old)

    def _one(self, name):
        parts = name.split("/")
        try:
            if parts[0] == "collection":
                return _collection(self.ask(f"/collection/{parts[1]}")), KEEP_COLLECTION
            if len(parts) == 3:
                found = self.ask(f"/{parts[0]}/{parts[1]}/images", include_image_language="null")
                return _pictures(found), KEEP
            extra = "credits" if parts[0] == "movie" else "aggregate_credits"
            film = _film(parts[0], self.ask(f"/{parts[0]}/{parts[1]}", append_to_response=extra))
        except Missing:
            return None, KEEP_MISSING
        recent = (dt.date.today() - dt.timedelta(days=120)).isoformat()
        return film, KEEP_NEW if not film["date"] or film["date"] > recent else KEEP + random.randint(0, 10) * DAY

    def search(self, name, year):
        """The one film or series with exactly this title and (almost) this year, or None."""
        from .text import norm

        wanted, best = norm(name), None
        for kind, titles, date in (("movie", ("title", "original_title"), "release_date"), ("tv", ("name", "original_name"), "first_air_date")):
            for found in self.ask(f"/search/{kind}", query=name).get("results", []):
                found_year = int(found[date][:4]) if (found.get(date) or "")[:4].isdigit() else None
                if wanted not in {norm(found.get(t) or "") for t in titles}:
                    continue
                distance = abs(found_year - year) if found_year and year else 9
                if distance > 1:
                    continue
                score = (distance, kind != "movie", -(found.get("vote_count") or 0))
                if best is None or score < best[0]:
                    best = (score, kind, found["id"])
        return (best[1], best[2]) if best else None


def _credits(kind, raw):
    cast, crew = [], []
    if kind == "movie":
        source = raw.get("credits") or {}
        for p in sorted(source.get("cast") or [], key=lambda p: p.get("order") if p.get("order") is not None else 999)[:MAX_CAST]:
            cast.append([p["id"], p.get("name") or "", p.get("character") or "", p.get("profile_path")])
        for p in source.get("crew") or []:
            crew.append([p["id"], p.get("name") or "", p.get("job") or "", p.get("department") or "", p.get("profile_path")])
        return cast, crew
    source = raw.get("aggregate_credits") or raw.get("credits") or {}
    for p in sorted(source.get("cast") or [], key=lambda p: p.get("order") if p.get("order") is not None else 999)[:MAX_CAST]:
        roles = p.get("roles") or [{"character": p.get("character")}]
        cast.append([p["id"], p.get("name") or "", (roles[0] or {}).get("character") or "", p.get("profile_path")])
    for p in source.get("crew") or []:
        for job in p.get("jobs") or [{"job": p.get("job")}]:
            crew.append([p["id"], p.get("name") or "", job.get("job") or "", p.get("department") or "", p.get("profile_path")])
    if not any(c[2] == "Director" for c in crew):
        for p in raw.get("created_by") or []:
            crew.append([p["id"], p.get("name") or "", "Director", "Directing", p.get("profile_path")])
    return cast, crew


def _film(kind, raw):
    """Keeps only what the pages use, so tmdb.db stays small."""
    cast, crew = _credits(kind, raw)
    minutes = raw.get("runtime") or 0
    if kind == "tv":
        each = next((m for m in raw.get("episode_run_time") or [] if m), 0) or (raw.get("last_episode_to_air") or {}).get("runtime") or 0
        minutes = each * (raw.get("number_of_episodes") or 1)
    collection = raw.get("belongs_to_collection") or None
    return {
        "title": raw.get("title") or raw.get("name") or "",
        "original": raw.get("original_title") or raw.get("original_name") or "",
        "date": raw.get("release_date") or raw.get("first_air_date") or "",
        "minutes": minutes,
        "genres": [g["name"] for g in raw.get("genres") or [] if g.get("name")],
        "countries": [c["iso_3166_1"] for c in raw.get("production_countries") or [] if c.get("iso_3166_1")],
        "language": raw.get("original_language") or "",
        "poster": raw.get("poster_path"),
        "backdrop": raw.get("backdrop_path"),
        "collection": [collection["id"], collection.get("name") or ""] if collection else None,
        "studios": [[c["id"], c.get("name") or ""] for c in raw.get("production_companies") or [] if c.get("id")],
        "score": raw.get("vote_average") or 0,
        "votes": raw.get("vote_count") or 0,
        "cast": cast,
        "crew": crew,
    }


def _collection(raw):
    return {
        "name": raw.get("name") or "",
        "parts": [
            {"id": p["id"], "title": p.get("title") or p.get("name") or "", "date": p.get("release_date") or "",
             "poster": p.get("poster_path"), "votes": p.get("vote_count") or 0}
            for p in raw.get("parts") or [] if p.get("id")
        ],
    }


def _pictures(raw):
    """Wide pictures without any text on them, best first."""
    wide = [b for b in raw.get("backdrops") or [] if b.get("file_path") and not b.get("iso_639_1") and (b.get("width") or 0) >= 1200]
    wide.sort(key=lambda b: (-(b.get("vote_average") or 0) if (b.get("vote_count") or 0) >= 3 else 0, -(b.get("vote_count") or 0)))
    return [b["file_path"] for b in wide[:5]]
